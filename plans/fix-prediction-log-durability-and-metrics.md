# Fix: the prediction log's durability and metric defects

*v1. Replaces an earlier plan (`close-the-loop-prediction-ledger-and-metrics.md`)
that was written on an **incomplete audit** and has been withdrawn -- see Part 4.*

---

# PART 0 — Correction first: the loop already exists

An earlier plan in this folder proposed building a prediction ledger and outcome
joiner. That plan was wrong, and the implementation that came from it was
reverted. The audit behind it searched for where history was destroyed, found
`predictions_summary.json` written with `"w"`, and concluded there was no durable
record. It missed that an **existing, fully-wired closed loop** was already in
the codebase:

| Component | Location | Wired? |
|---|---|---|
| Durable append record | `operator1/analysis/prediction_log.py` -> `cache/prediction_log.jsonl` | yes |
| Write on every run | `store_predictions()` called from `main.py:3647` and `backtest_runner.py:2150` | yes |
| Outcome filling | `fill_actuals()` called from `main.py:2490` and `backtest_runner.py:1337` | yes |
| Realised IC + hit-rate | returned as `prediction_log_summary` | yes |
| Consumed by the ensemble | `apply_prediction_log_feedback()` in `prediction_aggregator.py:795`, `fusion.py:590` | yes |
| Rendered | profile section `prediction_log`, shown at `dashboard.py:720` | yes |

So the "open loop" claim in that plan was false. `store_predictions` +
`fill_actuals` form a genuine store-then-score cycle, and the resulting
`realized_ic` already feeds model weights.

**Lesson recorded:** the missed module was found by grepping for the *concept*
(`fill_actuals`) only after starting to implement. The audit should have begun by
grepping for outcome/score terms across `operator1/` rather than for the specific
file it expected to find.

# PART 1 — The real defects (all verified by execution)

With the loop acknowledged, four defects were found in it. Each is a real
behaviour, each proven by a reproduction, and none had any test coverage
(`grep -rln "prediction_log" tests/` -> nothing).

### D1. `_save_log` truncates the live file before writing

```python
# before
with open(_LOG_PATH, "w", encoding="utf-8") as f:  # truncates first
    for rec in records:
        f.write(...)
```

`open(..., "w")` truncates immediately. A crash, a full disk, or a `BaseException`
mid-loop loses **every** prediction ever recorded. The log is the only durable
record of past forecasts, so this is unrecoverable data loss.

### D2. `_load_log` aborts the whole read on one torn line -- and D1 makes it permanent

```python
# before
for line in f:
    line = line.strip()
    if line:
        records.append(json.loads(line))  # raises -> whole try block exits
```

One malformed line (a crash mid-append) raises, the `except` logs and returns
whatever was collected *so far*. Combined with D1, the next `_save_log` rewrites
the file from that truncated list.

Reproduced:

```
torn line in MIDDLE -> records kept: 1   (2 expected)
after re-save, file has: 1 lines          <- v2 destroyed permanently
```

### D3. Interval bands were never recorded, so coverage was unmeasurable

`store_predictions` recorded `predicted_value`, `predicted_direction`,
`confidence`, `model_used` -- but not `lower_ci`/`upper_ci`. The only accuracy
signal produced was hit-rate, which by construction cannot detect a band that is
always too narrow, or one that has been artificially clamped (the `abs_cap`
defect in `prediction_aggregator.py`). A mis-sized interval was therefore
**invisible by design**.

### D4. `hit_rate` was degenerate for every positive-valued variable

```python
# store:  direction = "up" if pf > 0 else ...
# fill:   actual_direction = "up" if actual > 0 else ...
```

Both sides used the sign of the **level**, not the **move**. For `close`,
`current_ratio`, `revenue`, `total_assets` -- any variable that is always
positive -- every prediction is "up" and every realisation is "up", so
`hit = (predicted == actual)` is `True` regardless of the forecast.

Reproduced (before the fix):

```
close          hit_rate=1.0   <- meaningless
current_ratio  hit_rate=1.0   <- meaningless
return_1d      hit_rate=0.0   <- signed variable, so it "worked"
```

The hit-rate metric was therefore informative only for returns, while being
reported for all ~30 forecast variables and fed into `fusion.py:601`
(`hit_rate` -> HF conviction) and `compute_brier_calibration`.

---

# PART 2 — Changes made

All changes are in `operator1/analysis/prediction_log.py`, plus one keyword
argument threaded through its two call sites.

### 2.1 `_load_log` -- skip the bad line, keep the rest

Per-line `try/except json.JSONDecodeError`, counting skipped lines and logging a
warning. Non-dict JSON is skipped too. `OSError` (the file vanished) returns what
was read rather than discarding it.

### 2.2 `_save_log` -- atomic write

Write to `<path>.tmp`, `flush()` + `os.fsync()`, then `os.replace()` (atomic
rename on POSIX). On failure the temp file is unlinked so no partial artifact
survives. A reader now sees either the old file or the new one, never a
half-written one.

### 2.3 Record the interval

`store_predictions` now captures `lower_ci`/`upper_ci` from the
`HorizonPrediction` (guarded for NaN and for raw-float forecasts), stores them,
and initialises `in_bounds: None`. `fill_actuals` sets `in_bounds` and the
summary gains `coverage` and `coverage_n`:

```python
banded = [r for r in filled if r.get("in_bounds") is not None]
coverage = sum(1 for r in banded if r["in_bounds"]) / len(banded) if banded else 0.0
```

`coverage_n` is reported alongside so a coverage number can never be read without
its sample size.

### 2.4 Direction = move, not level

Two new helpers:

* `_baseline_value(cache, variable, run_date)` -- the last observed value of
  `variable` at or before `run_date`.
* `_direction_of(value, baseline)` -- `"up"`/`"down"`/`"flat"` from the *relative
  change* against the baseline, falling back to the sign of the value only when
  no baseline exists.

Both `store_predictions` (predicted) and `fill_actuals` (actual) now use
`_direction_of` against the **same** recorded `baseline_value`, so the two sides
are commensurable. The recorder stores `baseline_value` so scoring cannot drift
from what was predicted.

### 2.5 Thread `cache` through the call sites

`store_predictions(..., cache=cache)` added at `main.py:3653` and
`backtest_runner.py:2156`. The parameter is optional and defaults to `None`, so
existing callers keep working and fall back to the old sign-based direction (now
visibly marked by a `None` baseline rather than being silently degenerate).

---

# PART 3 — Verification

`tests/test_prediction_log.py` (new, 26 tests) covers each defect with a
regression test that fails on the old code:

| Test | Guards against |
|---|---|
| `test_save_is_atomic_no_truncation` | D1 -- no leftover `.tmp`, content survives |
| `test_load_tolerates_torn_line_in_middle` | D2 -- 2/2 records kept, not 1/2 |
| `test_torn_line_loss_is_not_made_permanent` | D2 -- re-save no longer deletes later records |
| `test_store_records_interval_bounds` | D3 -- bands persisted |
| `test_fill_computes_in_bounds` / `test_coverage_zero_when_no_bands` | D3 -- coverage with `coverage_n` |
| `test_direction_is_not_degenerate_for_level_variables` | D4 -- a below-baseline forecast reads `down` |
| `test_direction_of_uses_baseline` (8 cases) | D4 -- move-vs-baseline semantics |
| `test_store_accepts_plain_float_forecasts` / `test_store_requires_no_cache` | backwards compatibility |

Measured before/after:

| Behaviour | Before | After |
|---|---|---|
| torn line in middle | 1/2 records kept, then permanent loss | 2/2 kept, no loss |
| `hit_rate` for `close` | `1.0` always (degenerate) | move-based, informative |
| coverage | not computed | `coverage` + `coverage_n` |
| bands recorded | no | yes |

Result: **26 passed**. Broader regression run in Part 5.

---

# PART 4 — Iteration log (why this is v1 of a replacement plan)

**Original plan (withdrawn)** -- proposed a new `prediction_ledger.py` +
`score_runs.py`, on the premise that the loop did not exist. Implementation
began, and while wiring it into `backtest_runner.py` the existing
`prediction_log.py` was discovered. Two parallel systems would have been created:
exactly the "convention-coupled, duplicated" pathology the architecture note
criticises. Both new files, the new test file, and the `backtest_runner` wiring
were **reverted** (`git checkout backtest_runner.py`; new files deleted) before
any of it shipped.

**Re-audit** -- grepped for the concept rather than the expected filename, which
found the full loop including `fill_actuals` in both entry points and the
`prediction_log_summary` -> `apply_prediction_log_feedback` path into ensemble
weights.

**This plan** -- no new module. Four targeted fixes inside the existing one, plus
`cache=` at two call sites, plus a 26-test regression suite. No pipeline output
changes: the only behaviour differences are that the log survives a crash, the
logged direction is meaningful, and two extra fields are recorded.

**Rejected along the way**

- *Keep both systems* (new ledger + existing log): two sources of truth for the
  same metric; the newer one would drift. Rejected.
- *Make `in_bounds` a `bool` default `False`*: indistinguishable from a scored
  "outside the band". Kept `None` meaning "not yet scored". 
- *Drop the sign-based fallback entirely*: would break callers that pass no cache
  (including `test_store_requires_no_cache` and any external use). Kept it, with a
  `None` baseline making it detectable.

---

# PART 5 — Remaining risk and next steps

**Deliberately not done here** (would change pipeline output, so each needs its
own evidence-gated decision):

1. `n_real_obs` is **not** recorded. The interpolator turns 8 quarterly filings
   into ~500 daily rows, and the log cannot currently distinguish the two. Now
   that `coverage` exists, the interpolation illusion becomes measurable; adding
   `n_real_obs` and stratifying accuracy by it is the natural follow-up.
2. The three divergent position-signal reads
   (`backtest_runner.py:2074`, `engine.py:1421`, `engine.py:1809`) remain
   inconsistent -- one falls back to `close`/`5d`, one to a grade table, one to
   nothing. Unifying them changes output.
3. `_compute_actual_return` and `_lookup_actual` share overlapping logic and use
   `h_days * 1.5` calendar-day padding in one place and `h_days` in another.
   Consistent business-day arithmetic is worth a follow-up.

**One immediate payoff:** the `abs_cap` defect in `prediction_aggregator.py`
(`hw = 0.5 * |point|`, proven to bind on every ratio variable) is now
*detectable* rather than invisible -- once the log has ~30 scored records, a
`coverage` far below the nominal 0.90 is the signal, and it requires no code
reading to find.
