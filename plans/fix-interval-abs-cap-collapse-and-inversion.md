# Fix: `abs_cap` interval collapse + post-cap interval inversion

> **STATUS: IMPLEMENTED (2026-12-05).** Both bugs below were confirmed by
> execution and are now fixed. The resolution differs from this plan's PART 2 in
> one important way -- see "Resolution as built" immediately below, which
> supersedes PART 2 where they disagree. The rest of this document is kept as the
> original evidence and reasoning.

## Resolution as built

**Bug 1 (collapse) — FIXED.** The cap is no longer a fraction of the point
forecast. It is a bounded multiple of the *honest base half-width* captured
before any widening phase:

```
_cap_hw = _base_hw * _CAP_MAX_BASE_MULTIPLE     # 12.0
```

Why not the dispersion form in PART 2 below: the RMSE-derived base interval is
legitimately ~4.8x the variable's daily-change sigma (validation RMSE is not
realised stdev), so a 6-sigma cap binds at *every* horizon and would have erased
the widening phases exactly as `abs_cap` did. Measured before choosing:

```
hz     natural_hw   rw90_hw   bloat   cap6s
1d       0.131600  0.007585   17.35  0.0277
252d     2.089085  0.120409   17.35  0.4392
```

A point-relative ceiling was also removed from the normal path: for
`current_ratio` (~1.6) the honest width exceeds 0.5 * |point|, so any
`c * |point|` ceiling reinstates the same bug. It survives only in the
degenerate branch where no base interval exists.

**Bug 2 (inversion) — FIXED** via `min(point, point - hw)` / `max(point, point + hw)`
at the clamp site, so ordering holds by construction.

**Verification.** `tests/test_interval_invariants.py` (15 contract tests) was
written *first* and failed on 3 assertions before the fix:

```
FAILED test_width_scales_with_input_magnitude      ratio=1.0000 (pinned)
FAILED test_width_is_not_a_constant_fraction_of_point  {'current_ratio': 0.5, 'debt_to_equity_abs': 0.5}
FAILED test_low_survival_widens_bands              0.813923 -> 0.813923 (no widening)
```

All three pass after. Bands now widen at every horizon with survival
(`1d 0.1316 -> 0.1369`, `252d 2.0891 -> 3.2590`), and `hw/|point|` is no longer
0.5.

**Instrumentation added**, so this class of bug is visible from run output rather
than by reading code: `prediction_ledger` now reports coverage, mean interval
width, Winkler interval score, a bounded Coverage-Width Criterion, and
size-stratified coverage (MAPIE's RCS/RMWS/MWI/CWC/SSC).

---

*Plan v4. Two real bugs in `operator1/models/prediction_aggregator.py`, found while
verifying the docs' "0 blocking issues" claim. Both proven by execution.*

---

## PART 0 — Evidence

### Bug 1: `abs_cap` erases all uncertainty information

`prediction_aggregator.py:3251-3257`:

```python
# Absolute cap: 50% of price at any horizon
if not math.isnan(point) and abs(point) > 0:
    _abs_max_hw = abs(point) * 0.50
    _cur_hw_abs = (upper - lower) / 2.0
    if _cur_hw_abs > _abs_max_hw:
        lower = point - _abs_max_hw
        upper = point + _abs_max_hw
        interval_source += "+abs_cap"
```

The cap is a **fixed fraction of the point forecast**, not of the variable's
natural scale or realized volatility. For any variable whose magnitude is
comparable to its own band width, the cap binds *every time*, so the interval
stops encoding uncertainty at all and becomes `point ± 0.5·|point|`.

Proof (real code, synthetic fixture from `tests/`):

```
no_mc        point=1.627845 hw=0.813923 cap0.5*|pt|=0.813923 src=rmse+bma+abs_cap
mc(surv<1)   point=1.627845 hw=0.813923 cap0.5*|pt|=0.813923 src=rmse+bma+abs_cap
             survival_adjusted=True in the mc run, yet the width is identical
```

`hw/|point| = 0.500000` exactly, for **both** `current_ratio` and
`debt_to_equity_abs`.

Isolating the cap by patching only that line (`_abs_max_hw = abs(point) * 5000`):

```
WITH cap  hw(no_mc)=0.813923 hw(mc)=0.813923 equal=True
NO cap    hw(no_mc)=2.089085 hw(mc)=3.258973 equal=False
```

So the cap is the sole reason survival-driven widening is invisible. This is a
**functional regression of the confidence-band work** (`full-implementation-plan-confidence-band-fix-...md`),
which explicitly lists "width caps" as one of its six expert methods. The cap was
meant to be a *safety net*; it has become the *only* rule that fires.

Consequence chain:
- `survival_adjusted`, `between_model_std`, copula tail multiplier, IV blend,
  ATH scaling, scenario weights — **all** computed, then discarded.
- `_band_derived_confidence()` (`:1244`) consumes the band width, so confidence
  becomes a function of `0.5·|point|` too.
- `profile_builder.py:496-516` and `report_generator.py:849-857` publish the
  clamped numbers to the user as if they were calibrated.

### Bug 2: intervals can be inverted (`upper < lower`)

There is an ordering guard, but it runs **before** three later mutation sites,
and nothing re-validates afterwards. `HorizonPrediction(...)` is then built at
`:3394` with `lower_ci=lower, upper_ci=upper` uninspected.

Proof — `close` / `1d`, real code:

```
point_forecast: 82.82725464491043
lower_ci:       82.82725464491043
upper_ci:        1.6557578441998402
INVERTED (upper<lower): True
```

Root cause, in order of execution:

| Line | Site | Can break ordering |
|---|---|---|
| 3220-3223 | Phase 3.9 invariant guard (`lower <= point <= upper`) | catches problems **here only** |
| 3254-3257 | `abs_cap` | sets `point ± 0.5·|point|` (symmetric, so ordering holds **if `point` was already replaced**) |
| 3308-3309 | **P2 clamp** — rewrites `point` (`point = _clamped`) and then only *narrows* the relevant side | **`point` moves but the opposite bound does not** |
| 3335-3339 | **QR bounds** — `lower = _p05` / `upper = _p95` from quantile forecasts | `_p05`/`_p95` are never compared to `point` |
| 3351-3352 | **distributional** — `point ± _cond_hw` | safe (symmetric) |
| 3389 | `_constrained_point_forecast(point, lower, upper, ...)` | returns `raw_forecast` unchanged when `lower >= upper` (`:681-683`) — so it **cannot repair** an inverted pair |

`_constrained_point_forecast` is the last mutation of `point` with no re-banding,
and its early-return silently passes an inverted interval through.

---

## PART 1 — Files to change

| File | Change | Lines |
|---|---|---|
| `operator1/models/prediction_aggregator.py` | (a) cap becomes scale-relative + records clamping; (b) add `_finalize_interval()` and call it before construction | ~3251-3257, ~3388-3394, new helper near `:1140` |
| `tests/test_phase6_prediction_aggregator.py` | 5 stale assertions (`mask_applied`), 1 masking-design test, +4 new tests | 467, 498, 816, 1177, 1854 |
| `config/global_config.yml` | new `prediction_intervals` block (cap policy + optional cap factor) | new section |
| `operator1/report/report_generator.py` | surface "width clamped" so a truncated interval is not presented as calibrated | ~845-860 |
| `operator1/report/profile_builder.py` | persist `interval_clamped` / `interval_source` into the profile | ~490-520 |

**Not changed:** `conformal.py` (its own `predict_interval` is independent),
`forecasting.py` (produces point forecasts + metrics only), `monte_carlo.py`
(produces `terminal_values`, consumed read-only).

---

## PART 2 — Exact changes

### 2.1 `prediction_aggregator.py` — replace the absolute cap

Replace lines 3251-3257 with a scale-relative cap that cannot silently bind:

```python
            # Width cap -- safety net only.  The cap must scale with the
            # variable, never with the point forecast: a fixed fraction of
            # `point` binds permanently for ratio-type variables and erases
            # every widening step above (survival, BMA, copula, IV, ATH).
            if not math.isnan(point) and not math.isnan(lower) and not math.isnan(upper):
                _cap_hw, _cap_kind = _interval_width_cap(
                    var_name=var_name,
                    point=point,
                    last_value=last_value,
                    horizon_days=horizon_days,
                    cache=cache,
                )
                if _cap_hw is not None and _cap_hw > 0:
                    _cur_hw = (upper - lower) / 2.0
                    if _cur_hw > _cap_hw:
                        lower = min(point, point - _cap_hw)
                        upper = max(point, point + _cap_hw)
                        interval_source += f"+cap_{_cap_kind}"
                        interval_clamped = True
```

### 2.2 new helper `_interval_width_cap()` (place near `compute_uncertainty_bands`, ~`:1190`)

```python
def _interval_width_cap(
    *,
    var_name: str,
    point: float,
    last_value: float | None,
    horizon_days: int,
    cache: "pd.DataFrame | None" = None,
) -> tuple[float | None, str]:
    """Maximum plausible half-width for *var_name* at *horizon_days*.

    The cap exists to stop multiplicative blow-up (copula x IV x ATH x
    distributional all multiply), NOT to define the interval.  It therefore
    scales with the variable's own recent dispersion, falling back to its
    observed range -- and only then to a fraction of `point`.

    Returns (half_width_cap, kind) where kind is a short tag recorded in
    ``interval_source`` so a clamped interval is auditable downstream.
    """
    cfg = _prediction_interval_cfg()          # reads global_config.yml
    if cfg.get("cap_mode") == "off":
        return None, "off"

    k = float(cfg.get("cap_sigma_multiple", 6.0))   # 6 sigma of realized change
    # 1) Preferred: realized dispersion of the variable itself.
    if cache is not None and var_name in getattr(cache, "columns", ()):
        s = pd.to_numeric(cache[var_name], errors="coerce").dropna()
        if len(s) >= 30:
            d = s.diff().dropna()
            sd = float(d.std())
            if sd > 0 and not math.isnan(sd):
                return k * sd * math.sqrt(max(horizon_days, 1)), "disp"
            rng = float(s.max() - s.min())
            if rng > 0:
                return 1.5 * rng, "range"
    # 2) Price-like variables: use price volatility.
    if var_name in ("close", "open", "high", "low") and cache is not None:
        if "volatility_21d" in getattr(cache, "columns", ()):
            v = pd.to_numeric(cache["volatility_21d"], errors="coerce").dropna()
            base = last_value if (last_value and not math.isnan(last_value)) else point
            if len(v) >= 5 and base:
                vol = float(v.iloc[-1])
                if vol > 0 and not math.isnan(vol):
                    return k * vol * abs(base) * math.sqrt(max(horizon_days, 1)), "vol"
    # 3) Last resort: keep the old semantics but much looser, and be honest
    #    that it is a fallback rather than a calibration.
    hard = float(cfg.get("fallback_point_fraction", 3.0))
    return abs(point) * hard, "fallback"
```

Note the deliberate change of the last-resort factor from `0.50` to `3.0`: a
"cap" that is 3x the point is a genuine outlier guard, whereas 0.5x is a
*calibration* and does not belong in a safety net.

### 2.3 new helper `_finalize_interval()` — the missing post-mutation guard

Place immediately before `pred = HorizonPrediction(` at `:3394`:

```python
            # Final invariant: the pair handed to HorizonPrediction must be
            # ordered and must bracket the (possibly re-pointed) forecast.
            # Every earlier guard runs before the P2 clamp, QR bounds and the
            # constrained-point optimiser, all of which mutate one side only.
            lower, upper, point, interval_source = _finalize_interval(
                point, lower, upper, interval_source,
                var_name=var_name, horizon=h_label,
                min_hw_pct=_MIN_HW_PCT,
            )
```

```python
def _finalize_interval(
    point: float,
    lower: float,
    upper: float,
    interval_source: str,
    *,
    var_name: str = "",
    horizon: str = "",
    min_hw_pct: float = 0.01,
) -> tuple[float, float, float, str]:
    """Guarantee ``lower <= point <= upper`` on the values about to be stored.

    Idempotent and cheap.  Logs (once per call site) whenever it has to repair
    a pair, because a repair means an upstream stage produced an inconsistent
    interval and that should be visible rather than silently smoothed over.
    """
    if math.isnan(point) or math.isnan(lower) or math.isnan(upper):
        return point, lower, upper, interval_source

    repair = False
    if upper < lower:
        lower, upper = upper, lower
        repair = True
        interval_source += "+order_fix"

    hw = (upper - lower) / 2.0
    if point < lower or point > upper:
        # Expand symmetrically around the point, preserving the observed
        # half-width so the interval still carries the original uncertainty.
        hw = max(hw, abs(point) * min_hw_pct)
        lower, upper = point - hw, point + hw
        repair = True
        interval_source += "+bracket_fix"

    if repair:
        logger.warning(
            "Interval repaired for %s/%s (source=%s, point=%.6g)",
            var_name or "?", horizon or "?", interval_source, point,
        )
    return point, lower, upper, interval_source
```

This is a *repair with a warning*, not a silent clamp: if it fires in
production, that is a signal to fix the upstream stage.

### 2.4 thread `interval_clamped`

- Initialise `interval_clamped = False` next to `interval_source` assignments
  (first one at `:3048`/`:3071`).
- Add to `HorizonPrediction` as a dataclass field with a default
  (`interval_clamped: bool = False`) — appended **last** so all existing
  positional construction keeps working.
- Include it in `to_dict()` (that block already lists fields at `:1959-1975`).

### 2.5 `config/global_config.yml`

```yaml
prediction_intervals:
  # "dispersion" = cap scales with the variable's own realized dispersion (default)
  # "off"        = no cap (debug only)
  cap_mode: dispersion
  cap_sigma_multiple: 6.0        # 6 sigma of the variable's own daily change
  fallback_point_fraction: 3.0   # last-resort cap as a multiple of |point|
```

Accessor with a safe default so a missing section never crashes the pipeline.
Note the real API is `get_global_config()` — `config_loader.load_config()`
requires a name argument, so `load_config()` is **not** callable with no args:

```python
def _prediction_interval_cfg() -> dict:
    try:
        from operator1.config_loader import get_global_config
        return dict(get_global_config().get("prediction_intervals", {}) or {})
    except Exception:
        return {}
```

### 2.6 reporting: stop presenting clamped numbers as calibrated

`report_generator.py` (~849) and `profile_builder.py` (~496, ~512):

- persist `interval_clamped` alongside `lower_ci`/`upper_ci`;
- when `interval_clamped` is true, render the band with a marker, e.g.
  `1.63 [0.81, 2.44]*` plus a footnote `* width capped — true uncertainty may be wider`.

Rationale: a capped band shown as a calibrated 90% interval is a correctness
problem, not a cosmetic one.

### 2.7 tests

**Fix the 5 stale ones** (they assert a design that was deliberately reversed):

At `:467`, `:498`, `:816`, `:1177` the assertions are
`assertTrue(mask.mask_applied)` / `assertIsNone(mask.next_day_open)` etc.
`prediction_aggregator.py:1386` now sets `mask_applied = False` with the comment
*"masking deferred to report layer"*, and `:1360-1370` computes all OHLC values.
So update those tests to the current contract:
`assertFalse(mask.mask_applied)`, and assert the OHLC values are **populated
floats** (`next_day_low`, `next_day_high` not NaN) — plus add one test that the
report layer applies the display mask.

**Fix `:1854`** (`interval_source == "rmse"`): relax to
`assertTrue(pred.interval_source.startswith("rmse"))`, because augmentation tags
(`+bma`, `+cap_disp`, …) are by design.

**New tests:**

| Test | Asserts |
|---|---|
| `test_cap_does_not_erase_survival_widening` | `hw(mc, surv=0.72) > hw(mc=None)` for a ratio variable — the exact bug |
| `test_no_inverted_interval_any_variable` | for every prediction in a full run: `lower <= point <= upper` and both finite |
| `test_interval_source_records_cap` | when the cap binds, `"+cap_"` appears and `interval_clamped is True` |
| `test_finalize_interval_repairs_inversion` | `_finalize_interval(5.0, 6.0, 4.0, "x")` returns ordered bounds bracketing 5.0 and tags `+order_fix` |
| `test_close_1d_interval_ordered` | the concrete reproduction: `close`/`1d` must never invert |

---

## PART 3 — Ripple analysis (and what changes in response)

### R1. Cap on `close` disappears → large price bands

`close`/`252d` without the cap had `hw/|pt| = 0.70` vs `0.33` capped.
**Response:** the dispersion cap still applies (6σ of the variable's own daily
change), and the pre-existing MC-percentile override (`:3077-3096`) plus the
Phase 3.10 `mc_cap` (`:3227-3248`) still bound long horizons. So `close` keeps
two independent caps after the change; only the *ratio-variable* pathology is
removed. **Verify:** new test asserting `close`/`252d` half-width stays below the
MC P5/P95 envelope.

### R2. `_band_derived_confidence` will read wider bands

Confidence for ratio variables will drop (bands narrow → confidence rises;
bands widen → confidence falls). **That is the intended correction**: confidence
was previously inflated by the artificial narrowing.
**Response:** check the confidence distribution after the change; the function
already clamps to `[0, 1]`. **Verify:** assert confidence stays in `[0,1]` and
that a low-survival run produces lower confidence than a no-MC run (it currently
cannot, by construction).

### R3. `+abs_cap` tag disappears from stored profiles

Anything matching the literal string `abs_cap` breaks. Verified: **no consumer**
reads `interval_source` outside the module (grep found only the module itself and
two tests). **Response:** keep emitting a `+cap_*` tag, and update the two tests
that assert exact strings. **Risk: none.**

### R4. `interval_clamped` appended to the dataclass

Must be added **last**. Verified: `HorizonPrediction` is constructed in exactly
one production site (`:3394`, by keyword) and in tests by keyword. So appending
is safe. **Verify:** `test_phase6` dataclass-shape test at `:661` lists expected
fields — extend it.

### R5. `_finalize_interval` could mask a real bug forever

If it fires constantly, a warning flood hides which stage is broken.
**Response:** `logger.warning` (not debug), and the new
`test_no_inverted_interval_any_variable` fails first, so CI catches regressions
before the repair path is relied on. **Also:** keep the repair *purely*
defensive — it must never widen a *correct* interval (idempotent when
`lower <= point <= upper`).

### R6. Profile/PDF consumers of `lower_ci`/`upper_ci`

`profile_builder.py:496-516`, `report_generator.py:849-857`,
`backtest_runner.py:2241-2242`. All read the pair and are formatting-only.
**Response:** add `interval_clamped` to the same dicts; no signature change.
**Verify:** existing report tests still pass.

### R7. Backtest comparability

Changing intervals changes historical backtest output, so previously generated
backtest artifacts are no longer comparable. **Response:** record `cap_mode` and
`cap_sigma_multiple` in `profile["meta"]` so old/new runs are distinguishable.

### R8. Interaction with the P2 clamp (re-point)

`_constrained_point_forecast` can move `point` inside `[lower, upper]` **after**
the cap. With the finalizer placed after it, the pair is validated *and*
re-bracketed, so a moved point can no longer produce `lower == point > upper`.
**Response:** place `_finalize_interval` after `_constrained_point_forecast`,
immediately before construction — not before it.

### R9. Does this touch the Kaggle/dashboard work?

No. Different files. The Kaggle plan (`kaggle-mode-and-repo-cleanup.md`) is
independent. **No conflict.**

### R10. Is the existing `:3220` guard now redundant?

Not redundant — it runs *before* the cap and keeps the cap's own bookkeeping
sane. Keeping both is intentional: the early guard keeps intermediate values
consistent, the finalizer guarantees the stored pair. They are cheap.

### R11. Re-check: is `abs_cap` the only width cap?

No — Phase 3.10 has `mc_cap` (`:3227-3248`), scoped to
`mc_result is not None and var_name == "close"` and driven by MC P5/P95. **That
one is legitimate** (it derives from simulated outcomes, not from `point`) and
must **not** be changed. Only the `abs_cap` is being replaced.

### R12. The `+floor` step also scales with `|point|` — do not "fix" it

`prediction_aggregator.py:3134-3141` sets a *minimum* half-width of
`|point| * 0.01 * sqrt(horizon_days)`. This is the same `|point|`-proportional
shape but the opposite polarity (a floor, not a ceiling), and it is
mathematically justified: 1% of price per √day is a real volatility floor that
stops a degenerate `$0.45` band on a `$250` stock.

Consequences the change must respect:

1. Bands can never collapse to zero after the cap is loosened, because the floor
   still holds. So removing the 0.50 ceiling cannot produce `hw == 0`.
2. At `252d` the floor is `0.159 * |point|`. The new fallback cap
   (`3.0 * |point|`) is far above it, so floor and cap can never fight.
3. The floor runs **before** the cap (`3134` vs `3251`), so the finalizer at
   `:3394` remains the only ordering authority.

**Response:** leave `+floor` untouched. Document in the code comment that
`+floor` is an intentional `|point|`-proportional **lower** bound so nobody
"fixes" it later by mistake. **Verify:** assert `hw > 0` and
`hw >= 0.01*|point|*sqrt(h)` for every prediction after the change.

### R13. Reordering `lower <= point <= upper` vs the floor

The finalizer expands symmetrically around `point`, which can never violate the
floor (it only widens). If a future floor change ever made the floor asymmetric,
the finalizer must be revisited. Flagged, not changed.

### R14. No scored metric consumes band width (checked)

`backtest_runner.py:2235-2244` copies `point_forecast` / `lower_bound` /
`upper_bound` verbatim into `summary["aggregated_predictions"]` — it does not
compute Winkler score, pinball loss, or empirical coverage from them. Grep for
`winkler|pinball|interval_score|empirical coverage` returns no such consumer in
`operator1/` or `backtest_runner.py`.

So widening the bands changes **reported numbers but not any computed score**.
This is what makes the fix low-risk: nothing downstream re-derives a metric from
the width.

**Caveat to state honestly:** because no coverage metric exists, we currently
have **no way to measure** whether the new bands are better calibrated. Adding
empirical-coverage tracking is a genuinely valuable follow-up, but it is out of
scope here and would need its own plan.

### R15. No test pins exact band values (checked)

Only two test files touch `lower_ci`/`upper_ci`:

- `tests/test_phase6_prediction_aggregator.py` — relational assertions only
  (`assertGreater`, `assertLess`, `assertIn`), plus the one string equality on
  `interval_source` that step 4 fixes.
- `tests/test_phase7_report.py` — uses **literal** `150.0`/`160.0` in its own
  fixture (`:165-174`, `:416-417`); it never calls the aggregator.

So the band change breaks no value-pinned test. **No mitigation needed.**

### R16. Dataclass field ordering (re-verified)

`HorizonPrediction` is constructed in exactly one production site (`:3394`, all
keyword arguments) and in tests by keyword. Appending
`interval_clamped: bool = False` **last** is therefore safe, and the
field-list assertion at `tests/test_phase6_prediction_aggregator.py:661` must be
extended in the same commit or it will fail.

---

## PART 4 — Iteration log

**v1 (rejected)** — "just delete the abs_cap block."
Wrong: it exists to stop genuine multiplicative blow-up (copula x IV x ATH x
distributional all multiply). Deleting it re-opens that path.

**v2 (rejected)** — "raise `0.50` to `0.80`."
Wrong: still a fixed fraction of `point`, so it still binds permanently for
ratio variables. Verified: `hw/|pt|` was exactly `0.5`; any constant < 1 binds.

**v3 (rejected)** — "only fix `abs_cap`."
Wrong: the inversion bug is **independent** and reproducible with the cap
disabled (`close`/`1d` still inverted in the no-cap probe). Fixing one would have
left a wrong-data bug in place.

**v4 (this)** — scale-relative cap + post-mutation finalizer + honest reporting +
tests for both bugs. Two independent defects, two independent fixes, plus the
5 stale tests the docs never flagged.

**v4 revision** — after tracing R5 I noted the finalizer could hide upstream bugs,
so the plan adds a failing test *and* a warning; and after R8 I moved the
finalizer to **after** `_constrained_point_forecast` rather than before it.

---

## PART 5 — Execution order

| # | Step | Gate |
|---|---|---|
| 1 | `_finalize_interval` + call site before `HorizonPrediction` | `test_finalize_interval_repairs_inversion`, `test_no_inverted_interval_any_variable` |
| 2 | `_interval_width_cap` + config block + replace `abs_cap` | `test_cap_does_not_erase_survival_widening` |
| 3 | `interval_clamped` field + `interval_source` tags | `test_interval_source_records_cap` |
| 4 | Fix 5 stale masking/source tests | `pytest tests/test_phase6_prediction_aggregator.py -q` |
| 5 | Report/profile surfacing | report tests |
| 6 | Record `cap_mode` in `profile["meta"]` | profile schema test |

Order matters: step 1 is independent and immediately stops the inverted-interval
bug from reaching users. Step 2 restores uncertainty semantics.

## PART 6 — Verification

```bash
# unit
python3 -m pytest tests/test_phase6_prediction_aggregator.py -q
# expected: 114 passed (108 current passes + 6 repaired) + 5 new

# the two concrete reproductions
python3 -c "
import sys; sys.path.insert(0,'tests')
from test_phase6_prediction_aggregator import _make_cache,_make_forecast_result,_make_mc_result
from operator1.models.prediction_aggregator import run_prediction_aggregation
c=_make_cache(100); f=_make_forecast_result(['close']); m=_make_mc_result()
r=run_prediction_aggregation(c,f,m,save_to_cache=False)
for v,hs in r.predictions.items():
    for h,p in hs.items():
        assert p.lower_ci <= p.point_forecast <= p.upper_ci, (v,h,p.lower_ci,p.point_forecast,p.upper_ci)
a=run_prediction_aggregation(c,f,None,save_to_cache=False)
x=a.predictions['current_ratio']['252d']; y=r.predictions['current_ratio']['252d']
print('hw no_mc =', (x.upper_ci-x.lower_ci)/2)
print('hw mc    =', (y.upper_ci-y.lower_ci)/2)
assert (y.upper_ci-y.lower_ci) > (x.upper_ci-x.lower_ci), 'cap still erasing widening'
print('OK: ordered + survival widening preserved')
"
```

Regression guard for the rest of the suite:

```bash
python3 -m pytest tests/ -q --ignore=tests/test_live_wrappers.py \
  --ignore=tests/test_wrapper_smoke.py
```

## PART 7 — Out of scope

- Recalibrating conformal (`conformal.py`) — independent, and its own
  `predict_interval` does not use `abs_cap`.
- Changing the P2 clamp percentages (`_max_pct`), the MC percentile override, or
  the Phase 3.10 `mc_cap` — all measured as sound.
- The frequency-blindness / dead-`cache_builder` / Beyond-Bands-methods issues
  from the docs audit. Separate plans.
- Numeric parity of historical backtests (see R7).