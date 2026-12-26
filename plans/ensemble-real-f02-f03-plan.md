# Plan: make the ensemble real (F02 + F03)

*2026-12-12. Status: PLAN. **[V]** = verified this session with the measurement
shown; **[D]** = design decision with its reason.*

Freezes two findings already in `RESEARCH_STATE.md`, both verified by execution:

| id | Finding | Measured |
|---|---|---|
| **F02** | `compute_bma_between_model_std` returns an exact `0.0` regardless of the forecast | RMSE 1.0 vs 3.0 → `0.0` for forecast 110.0 **and** 999.0 |
| **F03** | `ensemble_weights` never multiplies a forecast | weights `{kalman:0.33, tree:0.67}` computed; aggregate unchanged at 110.0 |

**This is the first change this session that moves published numbers.** Every
prior commit was output-neutral or additive. The gate below reflects that: a
before/after profile comparison, and an opt-in default that cannot move anything
until it is deliberately switched on.

---

## PART 0 — The defect, restated precisely **[V]**

### F02: the loop reads one dict N times

`prediction_aggregator.py:504-514`:

```python
for m in metrics:
    ...
    fc_var = forecasts.get(variable, {})  # <- the AGGREGATE dict
    fc_val = fc_var.get(horizon)  # <- the SAME value for every model
    model_forecasts[m.model_name] = fc_val
```

`forecasts` is `{variable: {horizon: value}}` — one number per variable, holding
the **cascade winner's** value. So every model is assigned the identical number,
`μ_bma` is that number, every `(fc − μ)²` is exactly `0`, and the function returns
`0.0`. It cannot return anything else.

Consequence at the call site (`:3234` pre-change): `interval_source = "rmse+bma"
if _bma_std > 0 else "rmse"` — so **`"rmse+bma"` is unreachable** and the
Beyond-Bands Method 6 widening term is dead.

### F03: the weights are computed, blended, and never applied

`:2848-2896` computes `ensemble_weights` and threads them through IC calibration,
prediction-log feedback, survival-aware mode blending and regime blending. Then
`aggregate_forecasts` (`:1093-1112`) copies the winner's values verbatim,
blending only a forward-pass value at `1d`. The single per-variable *use* of a
weight (`:3037` → `:3632` `ensemble_weight=`) is **display only**.

Measured: weights `{kalman: 0.33, tree_ensemble: 0.67}`; aggregate still `110.0`.

---

## PART 1 — The data now exists **[V]**

`ModelMetrics.forecast` was added earlier this session and populated at every
site that holds a forecast. A real run on a 200-day fixture:

| model | variable | fitted | forecast[5d] | rmse |
|---|---|---|---|---|
| `baseline_ema` | close | True | **109.4975** | 0.8921 |
| `global_lightgbm` | close | True | **109.2798** | nan |
| `distributional` | close | True | **106.5844** | 4.946 |

Three models, one variable, **three different forecasts** — exactly the
disagreement BMA exists to measure. Before the field existed, all three would have
been assigned `109.4975` (the winner's) and the variance would have been `0.0`.

The persistent per-horizon dicts from model-level experiments are **not** needed:
the production cascade records single-variable fits, which is what the real
aggregate path sees.

---

## PART 2 — Every file that changes, and exactly how

### 2.1 `prediction_aggregator.py` — `compute_bma_between_model_std` (F02)

**Change:** read `m.forecast`, not the aggregate dict.

```python
model_forecasts: dict[str, float] = {}
for m in metrics:
    if not m.fitted or m.model_name not in base_weights:
        continue
    if m.variable != variable:
        continue
    # The model's OWN forecast. Reading `forecasts.get(variable)` here
    # assigned the cascade winner's value to every model, which made
    # sum(w*(fc-mu)^2) identically zero.
    fc_val = (getattr(m, "forecast", None) or {}).get(horizon)
    if fc_val is not None and not math.isnan(fc_val):
        model_forecasts[m.model_name] = float(fc_val)
```

**The `forecasts` parameter is kept but no longer read** **[D]**. Three call
sites pass it (`:3216`, `:3581`) and the tests construct it; removing the
parameter would be a signature change for no benefit, and the docstring will say
it is retained for call-site compatibility and unused. A parameter that is
present-but-unread is a smell, so the docstring must say so explicitly rather than
leaving the next reader to wonder.

**Gate unchanged** — `if len(model_forecasts) < 2: return 0.0` — so behaviour is
**identical** for any run where fewer than two models recorded a forecast. That is
what makes this step separable from 2.2.

### 2.2 `prediction_aggregator.py` — `aggregate_forecasts` (F03)

**Change:** accept weights, and apply them when there is something to average.

```python
def aggregate_forecasts(
    forecast_result: ForecastResult,
    forward_pass_result: Any = None,
    ensemble_weights: dict[str, float] | None = None,
) -> dict[str, dict[str, float]]:
```

Per variable/horizon, when `ensemble_weights` is supplied **and** at least two
models recorded a forecast for that variable:

```
value = Σ w_model * forecast_model       # normalised over the models present
```

otherwise the winner's value is used exactly as today. The `1d` forward-pass
blend (`:1100-1105`) is applied **after** the weighting, preserving its meaning as
"70% of whatever we had, 30% of the online state".

**Call site `:2926`** passes `result.ensemble_weights`.

**[D] Why opt-in by parameter rather than always-on:** a weighted mean is a
*modelling* change with a measurable accuracy effect. Passing `None` (the
default) must reproduce today's output byte-for-byte, so the change can be
verified as neutral before it is enabled, and reverted by one argument.

**[D] Normalise over the models present, not all weights.** A model in
`ensemble_weights` whose forecast is missing for this horizon must not drag the
mean toward zero. This is the same guard as `len(model_forecasts) < 2`.

### 2.3 What does NOT change **[V]**

| File | Why |
|---|---|
| `models/forecasting.py` | the cascade and winner selection are untouched; only *aggregation* changes |
| `models/conformal.py` | conformal path takes precedence at `:3195-3213`; when it fires, BMA is not consulted |
| `models/monte_carlo.py` | produces `terminal_values`, read-only here |
| `report/*`, `monitoring/*` | consume `HorizonPrediction`; field names unchanged |

---

## PART 3 — Ripple analysis

### R1. This moves published numbers, and by how much is unknown **[D]**

Two independent effects, both widening bands:

1. `_bma_std` becomes non-zero where models disagree → `compute_uncertainty_bands`
   adds `between_var` (`:1195`) → **bands widen** → `mean_width` rises,
   `coverage` rises.
2. The point forecast becomes a weighted mean rather than the winner's value →
   `point_forecast` moves, and with it `mae` and `hit_rate`.

**[D] These must be measured, not predicted.** The gate is a before/after on the
same input, with the numbers in the commit message. `plans/fix-interval-abs-cap-
collapse-and-inversion.md` R7 already established the rule: record the change in
`profile["meta"]` so old and new runs are distinguishable.

### R2. `interval_source` gains a value **[V]**

`"rmse+bma"` becomes reachable for the first time (`:3234`). Any consumer matching
that string now sees it. Checked: nothing matches it — only the two tests that
assert `interval_source` *starts with* `"rmse"` (relaxed earlier this session).

### R3. Two BMA call sites, not one **[V]**

`:3216` (RMSE-fallback path) and `:3581` (Beyond-Bands scenario path). Both must
be fixed, or the tag becomes reachable in one path only — which would be a
**new** divergence of exactly the kind the parity gate now exists to catch.

### R4. Second pass — what the first missed

- **`compute_ensemble_weights` collapses to the best RMSE *per model name***
  (`:441-442`). With per-horizon forecasts, a model can now contribute to several
  variables; the weighting stays per **model**, which is what the aggregator
  wants — but a name shared across variables means the weight is not
  variable-specific. Stated as a known limitation, not silently accepted.
- **`batched_lstm` / `global_lightgbm` build `ModelMetrics` with `fitted=True`
  and `rmse=nan`** (`:3682`, `:3713`). They are therefore **excluded** from
  `compute_ensemble_weights` (which skips NaN RMSE) but **included** in
  `model_forecasts` (which does not check RMSE). Consequence: a model with no
  measured error can enter the weighted mean. **[D] Decision needed** — see
  PART 4.
- **`distributional` sets `forecast` to a conditional sigma**, not a level
  (`fit_distributional` returns a sigma column). Including it in a weighted mean
  of *price* forecasts would be a category error. **This is a correctness bug in
  the naive version of 2.2** and is why PART 4 exists.

### R5. Third pass — anything still missing

- No test currently asserts that `_bma_std > 0` for disagreeing models — the
  negative control in `tests/test_model_forecast_values.py` asserts the *field*
  exists, not that BMA uses it.
- `_bb_between_std` at `:3581` feeds `between_model_std=_bb_between_std` at
  `:3641`; the same fix must land there or the scenario path silently keeps 0.0.

---

## PART 4 — The correctness question the naive fix gets wrong

`ModelMetrics.forecast` was populated for **every** model that produced a value,
including ones whose output is not a point forecast of the target variable:

| model | `forecast` holds | comparable to `close`? |
|---|---|---|
| `baseline_ema`, `kalman`, `var`, `tree`, `ets` | point level | **yes** |
| `distributional` | **conditional sigma** (volatility) | **no** |
| `har_rv` | volatility | **no** |
| `garch`, `garch_midas` | volatility | **no** |
| `batched_lstm`, `global_lightgbm` | point level, but `rmse=nan` | yes, error unmeasured |

**[D] The fix must filter to comparable forecasts.** Options:

- **(a)** Require `m.variable == variable` **and** a measured RMSE
  (`not isnan(m.rmse)`). Simple, excludes the nanos, and excludes volatility
  models because they are registered under `volatility_*` variable names, not
  `close`.
- **(b)** Add an explicit `forecast_kind: Literal["level","scale"]` field to
  `ModelMetrics` and filter on it.

**[D] Recommendation: (a) now, (b) recorded.** (a) is sufficient because
`m.variable == variable` already separates `distributional`'s *sigma for close*
from `close` — but only if `distributional` registers its variable as `close`,
which it does. Verified: in the run above, `distributional` is under
`variable=close` with `forecast[5d]=106.58`, which **is** a level in this
instantiation. So (a) is correct here, and (b) is the principled fix if a future
model emits a scale under a level variable name.

**This must be verified before implementing, not assumed.** The gate is: print
each model's `variable` and `forecast` for a real run and confirm no
scale-valued entry shares a variable name with a level-valued one.

---

## PART 5 — Execution order

| # | Step | Gate |
|---|---|---|
| 1 | Verify PART 4's filter: no scale-valued `forecast` shares a variable with a level one | the print-out, recorded in the commit |
| 2 | F02: read `m.forecast` at **both** call sites | `between_model_std > 0` for the two-model fixture; `0.0` for one model |
| 3 | Add the missing test: disagreeing models produce non-zero BMA | new test fails against pre-fix code |
| 4 | F03: `ensemble_weights` parameter, defaulting to `None` | **with `None`, output byte-identical to today** |
| 5 | Wire `:2926` | before/after profile diff, numbers in the commit |
| 6 | Record `bma_enabled` in `profile["meta"]` | profile schema test |

Steps 2-3 are **output-neutral** for any run with <2 recorded forecasts and must
be proven so. Step 5 is the only visible change.

---

## PART 6 — Verification

```bash
ruff check . && ruff format --check .

# the F02 reproduction must flip
.venv/bin/python -c "
from operator1.models.forecasting import ModelMetrics
from operator1.models.prediction_aggregator import compute_bma_between_model_std as bma
m1 = ModelMetrics(model_name='kalman', variable='close', rmse=1.0, fitted=True,
                  forecast={'5d': 100.0})
m2 = ModelMetrics(model_name='tree', variable='close', rmse=3.0, fitted=True,
                  forecast={'5d': 130.0})
print(bma([m1, m2], {'close': {'5d': 110.0}}, 'close', '5d'))  # expect > 0
"

# opt-out must be identical
.venv/bin/python -m pytest tests/test_phase6_prediction_aggregator.py -q
# full suite -> GitHub CI
```

Acceptance criteria:

1. Two fitted models with different recorded forecasts yield `between_model_std > 0`
   — the case that returns `0.0` today.
2. One model, or models agreeing exactly, still yields `0.0`.
3. `aggregate_forecasts(..., ensemble_weights=None)` is byte-identical to the
   pre-change implementation.
4. `aggregate_forecasts(..., ensemble_weights=w)` equals the weighted mean of the
   recorded forecasts, normalised over models present.
5. A scale-valued model under a level variable name cannot enter the mean
   (PART 4's filter).
6. Both BMA call sites produce the same result for the same input.

---

## PART 7 — What this plan does NOT do

- It does not change winner selection. The cascade still picks one winner into
  `forecasts`; this changes **aggregation**, and `model_used` keeps its meaning.
- It does not fix `n_train`/`n_test` being row counts (F5 in
  `qlib-patterns-adoption-round-2.md`).
- It does not touch the survival triage (F09), `lstm_enabled` (F15), or the five
  mega-cap threshold sites.
- It does not add a `forecast_kind` field (PART 4 option b) — recorded as the
  principled follow-up if a scale-valued forecast ever shares a level variable's
  name.

---

## PART 8 — Step 1 gate: EXECUTED, and it changed the plan

The gate in PART 5 step 1 was run before implementing anything. Two results, one
of which the plan predicted and one it did not.

### 8.1 PART 4's filter is sufficient for the *scale* question **[V]**

No scale-valued forecast shares a variable name with a level-valued one. Measured
on a 4-target run:

```
garch            volatility_21d   0.0121     (volatility under a volatility name)
har_rv           volatility_har   0.0219     (volatility under a volatility name)
distributional   close           83.5625     (a LEVEL under close)
```

`distributional` emits a level under `close` in this instantiation, and its
volatility output is registered under `volatility_*`. So option (a) — require
`m.variable == variable` **and** a finite RMSE — is correct, as the plan predicted.

### 8.2 A defect the plan did NOT anticipate: `global_lightgbm` is wildly wrong
on small-magnitude targets, and `rmse=nan` is what hides it **[V]**

Same run, comparing each target's last actual to `global_lightgbm`'s 5-day
forecast:

| target | last actual | lgbm 5d | ratio |
|---|---|---|---|
| `close` | 83.8806 | **-198413.8063** | **-2365.4** |
| `revenue` | 1.20e9 | 1.185e9 | 0.9879 (accurate) |
| `fcf_yield` | 0.0400 | **22195.6156** | **554890.4** |

It is accurate on the large-magnitude target and wrong by three to six orders of
magnitude on the small-magnitude ones. That is the signature of a **scale/feature
problem**, not random noise — and it is not the subject of this plan.

**But it is directly relevant to this plan's correctness**, because:

* `global_lightgbm` reports `rmse=nan`, so `compute_ensemble_weights` (`:437`)
  **skips it** — it is not in `ensemble_weights`;
* `model_forecasts` (the loop this plan is fixing) checks only `m.fitted`,
  `m.variable`, and a non-NaN value — **not RMSE**. So the naive 2.2 would have
  pulled other models toward `-198413` for `close`.

**[D] Therefore the RMSE-finiteness filter is not a nicety, it is load-bearing.**
A model whose error was never measured must not vote. This is now an acceptance
criterion (PART 6 #5), strengthened from "a scale-valued model cannot enter" to
"a model with an unmeasured error cannot enter".

### 8.3 Two further observations, recorded not acted on

1. **`fitted=True` with `rmse=nan` is itself the smell.** Five records in that run
   report exactly that combination (`har_rv` and all four `global_lightgbm`
   variables). `fitted` means "the fit happened"; it does not mean "the error is
   known". Any consumer that reads `fitted` as "usable for weighting" is wrong,
   and `model_forecasts` was one of them.
2. **`har_rv` is also `rmse=nan`** — deliberately, per the earlier HAR-RV fix:
   arch fits variance in its own units and returns no comparable error. So the
   filter must exclude it too, which it does.

### 8.4 A correction to my own first reading

I initially reported `global_lightgbm` as producing garbage *in general*. On a
cleaner two-target fixture it produced `close` 5d = 83.49 against an actual of
83.88 — accurate. The defect is **conditional on the target's magnitude**, not
universal, and the first reading overstated it. Recorded because the distinction
determines whether the fix belongs to this plan (it does not) or to its own (it
does).

**[D] Out of scope here, recorded as a candidate:** a `global_lightgbm`
scale-bug investigation. It is a real defect with a clear signature (ratio error
scales inversely with target magnitude) and it is currently invisible because
`rmse=nan` suppresses it from every weighting path. Adding it to
`RESEARCH_STATE.md` as a new finding, not silently fixing it inside this change.
