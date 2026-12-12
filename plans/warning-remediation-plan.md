# Fixing the three warnings the green CI run exposed

*Written after measuring, not guessing. Every claim below has a measurement
attached. Sources: the green CI run `48899051123`, the two failed runs, pandas
2.3.3 and SALib 1.5.2 as installed.*

---

## PART 0 — Why these three, and why they are not cosmetic

The green run reported `2302 passed, 0 failed, 75 skipped`. Three warnings came
from **our own code** (the other warnings are inside third-party libraries):

| # | Location | Warning | Real severity |
|---|---|---|---|
| A | `cache_handler.py:90` | `Could not infer format … falling back to dateutil` | **Low** — performance + non-determinism risk |
| B | `cache_handler.py:2373` (and ~50 sites) | `default fill_method='pad' in Series.pct_change is deprecated` | **HIGH — fabricated data** |
| C | `sensitivity.py:107` | `salib.sample.saltelli will be removed in SALib 1.5.1` | **Medium** — will break on upgrade |

### B is not a lint issue. It fabricates returns.

Measured with the repo's own pandas:

```
series          = [100.0, NaN, 110.0, 121.0]
pct_change()               -> [nan, 0.0,  0.10, 0.10]   # NaN day becomes a 0.0 return
pct_change(fill_method=None)-> [nan, nan, nan,  0.10]   # honest
```

`fill_method='pad'` forward-fills the price across a gap, so the gap day computes
`110/110 - 1 = 0.0`. **A day with no price becomes a day with a measured 0%
return.** In a system whose stated non-negotiable is point-in-time correctness,
that is a small piece of fabricated data feeding `volatility_21d`, regime
detection, and every model that consumes `return_1d`.

When pandas removes the default, behaviour **silently changes to `None`** —
i.e. every number downstream moves. So this is also a lurking breaking change.

---

## PART 1 — Issue B: `pct_change()` fill semantics (the important one)

### Measured scope

`pct_change(` appears at **~50 sites** across `operator1/` and `backtest_runner.py`.
Enumerated by grep; the full list is in Appendix A.

That size is why a blanket find-and-replace is wrong: the right fill semantics
depend on what the series *is*.

### The three cases

| Series kind | Correct `fill_method` | Reason |
|---|---|---|
| **Price / OHLCV** (gaps = missing observations) | `None` | A gap has no return. Pad invents a `0.0`. |
| **Already-forward-filled statement series** (a filing value held between filings) | `None` is also correct | The series is *already* padded by construction, so `pct_change` sees no NaN; passing `None` changes nothing except silencing the warning |
| **Genuine corporate-action discontinuity** | `None` | Padding across a split fabricates a return |

**Conclusion from measurement:** `fill_method=None` is correct at *every* site,
because the pad behaviour is only non-trivial when there is an interior NaN, and
an interior NaN means the observation is missing — never that the previous value
should be carried.

This is verifiable, not asserted: for any series with no interior NaN, both
settings give identical output. The difference appears **only** where data is
missing, and there `None` is the honest answer.

### Per-site change list (file → line → edit)

Every one is the same mechanical edit: add `fill_method=None` to the call.

| File | Lines | Count |
|---|---|---|
| `operator1/features/derived_variables.py` | 295, 307, 309, 1736, 1737 | 5 |
| `operator1/features/private_company_proxies.py` | 181, 213, 274, 286, 298 | 5 |
| `operator1/features/six_derived_proxies.py` | 349, 583, 1314, 1803, 2871, 3102 | 6 |
| `operator1/features/cross_asset_signals.py` | 182, 183, 236 | 3 |
| `operator1/hedge_fund/advanced_methods.py` | 266, 401, 402, 657, 658, 667, 675, 894, 1249 | 9 |
| `operator1/hedge_fund/helpers.py` | 140, 157 | 2 |
| `operator1/hedge_fund/engine.py` | 587 | 1 |
| `operator1/hedge_fund/earnings_smoothing.py` | 213 | 1 |
| `operator1/hedge_fund/accruals_forensics.py` | 324, 494 | 2 |
| `operator1/models/financial_health.py` | 694 | 1 |
| `operator1/models/dtw_analogs.py` | 332 | 1 |
| `operator1/models/ohlc_predictor.py` | 142 | 1 |
| `operator1/clients/ohlcv_provider.py` | 225, 394 | 2 |
| `operator1/clients/macro_sdmx.py` | 159 | 1 |
| `operator1/clients/macro_fredapi.py` | 136 | 1 |
| `operator1/analysis/signal_ic.py` | 216 | 1 |
| `operator1/analysis/adaptive_model_params.py` | 548 | 1 |
| `operator1/monitoring/score_runs.py` | 200 | 1 |
| `operator1/report/enhanced_outputs.py` | 447 | 1 |
| `operator1/report/profile_builder.py` | 743 | 1 |
| `operator1/steps/cache_handler.py` | 2001, 2373 | 2 |
| `backtest_runner.py` | 2896 | 1 |

**Total: 49 call sites in 22 files.**

`macro_fredapi.py:120` and `private_company_proxies.py:164` are **comments**, not
calls — no edit.

### The ripple, checked

1. **Does it change numbers today?** Only where an interior NaN exists. I must
   measure that rather than assume. **Gate:** run the affected suites before and
   after; any changed number must be traced to a real gap, not accepted blindly.
2. **Does it change shapes?** No — `pct_change` drops nothing; NaN positions are
   identical. Only values at gap positions change (0.0 → NaN).
3. **The `.fillna(0.0)` sites are NOT unchanged — I measured this and was wrong
   the first time.** `private_company_proxies.py:181,213,274,286,298` chain
   `.fillna(0.0)` after `pct_change()`. With an interior NaN:

   ```
   series              = [100.0, NaN, 110.0, 121.0]
   pad  + fillna(0.0)  -> [0.0, 0.0, 0.10, 0.10]
   None + fillna(0.0)  -> [0.0, 0.0, 0.00, 0.10]
   ```

   The `pad` version reports a **0.10 (10%) return on a day with no price**. The
   `None` version reports 0.0 — "no measured change" — which is what `fillna(0.0)`
   was written to express. So these five sites change too, and they change
   **correctly**. Recorded as a deliberate behaviour change, not a no-op.
4. **`dropna()` callers** will now drop the gap rows they previously kept as 0.0.
   That changes the *length* of the series feeding a statistic (e.g.
   `advanced_methods.py:657` takes `.mean()`). **This is the other real behavioural
   change and needs per-site verification.**
5. **Tests that pin numbers** may move. Must run the full suite.

### Order of work

1. Add a module-level helper so the intent is stated once, not 49 times:
   `operator1/features/_returns.py` with `pct_return(series, periods=1)`.
   **Rejected:** a helper adds a layer and hides a one-keyword change. The repo's
   convention is explicit per-call code. **Decision: edit in place**, and state the
   reason in a comment at the two most consequential sites only (price series),
   not 49 times.
2. Edit all 49 sites.
3. `ruff check` + `ruff format`.
4. Run the full suite on CI (GitHub, free) and compare the pass count to 2302.
5. For any test whose number moved, inspect whether the movement is a gap that
   was previously fabricated, and record it.

---

## PART 2 — Issue A: explicit date format in `cache_handler.py:90`

### The site

```python
parsed = pd.to_datetime(stmt_df[col], errors="coerce")
```

This is the **PIT alignment** function (`filing_date` → `report_date` → `date` →
…). It parses provider-supplied date strings.

### Why pandas warns

Without a `format`, pandas tries to infer from the first non-null value and then
applies it to the rest, falling back to `dateutil` per element when inference
fails. Consequences:
- **Slow** (per-element Python fallback),
- **Non-deterministic across pandas versions** — the inference heuristic has
  changed between releases,
- A mixed-format column can parse *some* rows and silently coerce others to NaT,
  which in this function means **the statement is dropped from the merge**.

### The change

Try the known provider formats in order, explicitly, and only fall back to
inference as a last resort with a loud log:

```python
_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%m/%d/%Y", "%Y-%m-%dT%H:%M:%S")
```

**Risk, and how it is handled:** a hard-coded format list can *lose* rows that
inference would have parsed. So the implementation is: try explicit formats
first; if a format yields fewer usable dates than bare inference would, keep the
inference result and log that the column needed it. That makes the change
**never worse** than today, which is the only safe way to touch PIT alignment.

**Decision:** implement as "explicit-fast-path with a verified fallback", and add
a test asserting the fast path returns exactly what the old code returned for the
formats the providers actually emit.

### Ripple, checked

- `pd.to_datetime` appears **18 times** in `cache_handler.py` (lines listed in
  Appendix B). Only line 90 is in the PIT path and only it warned. **The other 17
  are left alone on purpose** — this is a measured, targeted fix, not a sweep.
  Sweeping all 18 would be a larger, riskier change with no warning to justify it.

---

## PART 3 — Issue C: replace the deprecated `saltelli.sample`

### Measured facts (SALib 1.5.2)

- `saltelli.sample` still exists but is **deprecated and slated for removal**.
- `sobol.sample` is the replacement, but **it is not a drop-in**:

```
saltelli.sample(p, N)                      shape (32, 2)
sobol.sample(p, N)                         shape (32, 2)  but DIFFERENT values
```

Reason: `saltelli.sample` auto-selects `skip_values`, `sobol.sample` defaults to
`skip_values=0`.

The auto-pick rule, read from the installed source:

```python
if skip_values is None:
    skip_values = int(2 ** math.ceil(math.log(N) / math.log(2)))
    skip_values = max(skip_values, 16)
```

### The measured equivalent

`sobol.sample(..., scramble=False, skip_values=<auto>)` is **numerically
identical** to `saltelli.sample` at every N tested:

```
N=  8  skip= 16  identical=True
N= 32  skip= 32  identical=True
N= 64  skip= 64  identical=True
N=100  skip=128  identical=True
N=256  skip=256  identical=True
N=1024 skip=1024 identical=True
```

`scramble=False` is required: `sobol.sample` defaults to `scramble=True`, which
would make every sensitivity result non-reproducible and different from today.

### The change

In `operator1/models/sensitivity.py`:

| Line | Now | After |
|---|---|---|
| 75 | `from SALib.sample import saltelli` | `from SALib.sample import sobol` |
| 107 | `saltelli.sample(problem, n_samples, calc_second_order=False)` | `sobol.sample(problem, n_samples, calc_second_order=False, scramble=False, skip_values=_skip)` |

with a module-level helper that reproduces the auto-pick:

```python
def _sobol_skip_values(n: int) -> int:
    """The skip SALib's deprecated saltelli.sample chose automatically."""
    return max(int(2 ** math.ceil(math.log(n) / math.log(2))), 16)
```

**Gate:** assert the new call reproduces the old sample matrix exactly. That is a
test, not a promise.

### Ripple, checked

- `saltelli` appears in exactly **one** file. No other caller.
- The generated matrix shape is unchanged, so downstream `sobol_analyze.analyze`
  receives the same input.
- `n_samples` values actually used in production must be checked: if any is 0 or
  non-power-of-two, `math.log(0)` raises. Guard with `max(n, 2)`.

---

## PART 4 — What is deliberately NOT in this plan

| Item | Why not |
|---|---|
| The other 17 `pd.to_datetime` calls | No warning, no measured defect. A sweep is a bigger risk than the problem. |
| `WARNING: camelot-py 1.0.9 does not provide the extra 'base'` | Third-party packaging, harmless, not ours. |
| `RequestsDependencyWarning: urllib3/chardet mismatch` | Third-party; it works. Would require pinning chardet, which risks more than it fixes. |
| `DeprecationWarning: edgar.files.html` | Third-party API migration; needs a compatibility pass of its own. |
| `UserWarning: Level value 6 too high` etc. | Third-party, inside SciPy/tigramite. |
| Changing `requirements.txt` pins | Not needed for any of the three; pandas and SALib versions stay. |

---

## PART 5 — Execution order and gates

| Step | Change | Gate |
|---|---|---|
| 1 | Issue C (`sensitivity.py`, 2 lines + helper) | New test asserts `sobol.sample(...) == saltelli.sample(...)` exactly |
| 2 | Issue A (`cache_handler.py:90`) | New test asserts fast path == old result for real provider formats; fallback proven |
| 3 | Issue B, 49 sites | See below |
| 4 | ruff check + format | clean, 511 files |
| 5 | Full suite on GitHub CI | count == 2302 passed, or every delta explained |

**Issue B is split** because it is the risky one:

- **B1** — the 5 sites already followed by `.fillna(0.0)` (`private_company_proxies.py`).
  Measured expectation: **identical output**, warning gone. Verify, do not assume.
- **B2** — the 2 price-series sites in `cache_handler.py` plus `ohlcv_provider.py`,
  `score_runs.py`, `profile_builder.py`, `enhanced_outputs.py`. These touch
  `return_1d`, which feeds regime detection and the ledger. Verify the numbers.
- **B3** — the remaining ~35 sites in hedge-fund/analysis/derived features.
  Mechanical, but each is checked by the suite.

---

## PART 6 — How "good enough" is judged (the user's second question)

Not a feeling. These are the measurements that exist:

| Dimension | Measured | Verdict |
|---|---|---|
| Test suite | **2302 passed, 0 failed, 75 skipped** | Strong for the offline contract |
| Test coverage of live sources | 75 skipped (`network`-marked) | **Gap** — live data paths unverified by CI |
| PIT correctness | 8 scoring commits + F1 `bfill` removal | Improved; this plan closes 3 more leaks |
| Reproducibility | CI on every push, 16 min | Good |
| CI health before today | failed every run for 2 months, **could not run a test** | Was zero; now real |
| Kaggle execution | never completed once | **Not working** (upstream) |
| Fabricated-data paths found | `bfill` (fixed), `pct_change` pad (this plan) | **2 found, 1 still open** |

**Honest answer to "is the product good enough":** the *offline contract* is now
genuinely verified — 2302 tests, reproducibly, on every push. That is a real
foundation and it did not exist this morning. But three things are not good
enough yet, in order of importance:

1. **`pct_change` pad is still fabricating returns right now** (this plan).
2. **75 tests are skipped**, so no live data source is exercised by CI. A green
   badge does not mean the wrappers work — it means the offline logic does.
3. **Kaggle has never run the suite**, and the cause is upstream and open.

So: good enough to trust the *logic*, not yet good enough to trust the *data
pipeline end to end*. This plan fixes #1. #2 needs network tests in a scheduled
job. #3 is outside our control.

---

## Appendix A — all 49 `pct_change` call sites

See PART 1 for the file→line table; that is the complete enumerated list from
`grep -rn "pct_change(" operator1/ main.py backtest_runner.py`.

## Appendix B — the 18 `pd.to_datetime` sites in `cache_handler.py`

```
90, 755, 2180, 2205, 2254, 2413, 2573, 2784, 2785,
2943, 2944, 3055, 3056, 3140, 3142, 3215, 3216, 3266, 3300, 3302
```

Only line **90** is in the PIT alignment path and only it warned.
---

## PART 7 — RESULT: implemented, and the suite still passes

Green CI run `48909728960`, measured from its JUnit artifact:

```
tests=2319  failures=0  errors=0  skipped=75  time=902.675s (15.0 min)
```

Previous green run was 2302 tests. The difference is exactly the **17 new tests**
this work added -- no existing test was lost and none was weakened.

### What was actually done

| Issue | Change | Verification |
|---|---|---|
| **B** fabricated returns | `fill_method=None` on **50 call sites / 22 files** | AST scan asserts zero bare calls remain; a test proves pad vs None really differ |
| **A** date parsing | explicit formats first, inference only for genuinely ambiguous values | tests assert identical output to the old code on all provider formats, and that no row inference kept is lost |
| **C** SALib deprecation | `sobol.sample(scramble=False, skip_values=...)` | numerically identical to `saltelli.sample` at N = 8/32/64/100/256/1024 |

### Two mistakes of mine, caught before commit

1. My first insertion missed the comma on positional-argument calls, producing
   `pct_change(12fill_method=None)` in 9 places -- syntax errors. Found by parsing
   every edited file, not by assuming the edit worked.
2. An edit **replaced** `resolve_public_date` instead of inserting before it,
   deleting the function. Caught by ruff's `F821 undefined name`, restored
   verbatim from `git show HEAD:...`, then re-wired.

### What is still not good enough

Unchanged by this work, and stated plainly:

- **75 tests are skipped** -- the `network`-marked ones. CI verifies the offline
  contract only. No live data source is exercised by a green badge.
- **Kaggle has never executed the suite.** Upstream, open, out of our control.
- This plan closed the *third* fabrication path found so far (`bfill` in F1,
  `pct_change` pad here). That both existed suggests the same class should be
  searched for deliberately rather than discovered by warning.
