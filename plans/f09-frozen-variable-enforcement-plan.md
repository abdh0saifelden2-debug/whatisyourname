# Plan: make the survival triage actually enforce `frozen` (F09)

*2026-12-13. Status: PLAN, then IMPLEMENT. `[V]` = verified by reading code or
executing it, with the command shown. `[D]` = decision with its reason.*

## PART 0 — Why this, and the one fact that makes it safe

F09 is on the ledger as "the last of the declared-but-unread family". The triage
classifies every variable active/priority/frozen, stores the result, and one log
line reads it. Nothing acts on it.

**The fact that decides the design [V]:** the triage's own docstring already
defines frozen. `survival_regime_controller.py:92`, and `get_frozen_variables`
at `:672`:

> `""Return variables that should carry forward last value."""`

So "frozen" is not an open modelling question — the repo has written down what it
means, twice. My earlier session note that this "needs a modelling decision first"
was **wrong**: the decision exists, only the enforcement is missing. That is what
this plan implements.

**The second fact [V]:** the gate is reachable. `main.py:1750` builds the
controller from the cache and `main.py:3027` puts it on `PipelineState`, while
`run_stages` (which runs stage 4, hence forecasting) is called at `main.py:3050`.
Controller first, forecasting second. Contrast the `SegmentPlan` case, which was
unreachable until this session wired it.

## PART 1 — The defect, measured

### 1.1 The classification is real and non-trivial [V]

Executed against the live config:

```
tier variables: 30 across [('tier1', 7), ('tier2', 8), ('tier3', 9), ('tier4', 3), ('tier5', 3)]
  normal               active=30  frozen=0   []
  company_survival     active=24  frozen=6   ['gross_margin', 'operating_margin',
                                              'net_margin', 'revenue',
                                              'pe_ratio_calc', 'ev_to_ebitda']
```

`_TRIAGE_TABLE` (`:71`) freezes tiers 4 and 5 whenever the regime is not normal.
Those six variables are exactly `tier4 = gross_margin, operating_margin,
net_margin` and `tier5 = revenue, pe_ratio_calc, ev_to_ebitda`
(`config/survival_hierarchy.yml:44-53`), i.e. "Profitability" and
"Growth & Valuation" — the top of the survival hierarchy's liquidity-first
ordering.

### 1.2 Nothing consumes it [V]

```
get_active_variables     call sites: 0
get_priority_variables   call sites: 0
is_variable_frozen       call sites: 0
get_frozen_variables     call sites: 2  -- both len(...) inside a log line
                                           (main.py:1765, backtest_runner.py:1894)
```

The log line is misleading in a specific, checkable way: `frozen=6 vars` reads as
"6 variables were not computed". The truth is "6 variables were classified frozen
and then computed anyway", because the cascade never asks.

### 1.3 It is live in the *default* configuration [V]

```
config/global_config.yml:52   mode: full
```
Under `mode: full`, `_fast_tiers = set()` (`forecasting.py:3438`) and the comment
says *"all vars go through cascade"*. So there is no interaction where the fast
path accidentally covers tier4/5: in the default config every frozen variable is
fitted by LSTM, transformer and tree. This is not a fast-mode-only artifact.

### 1.4 The cost is concentrated where it does least good [V]

`_forecast_single_variable` (`:2857`) is per-variable, and all six frozen
variables are tier4/5, so they are *eligible* for the full neural cascade that
runs for the 9 tier3 variables. They are also the variables the hierarchy ranks
last. Whatever the cost of the cascade is, this is the wrong end of the list to
spend it on — which is what the triage table was written to express.

## PART 2 — Design

### 2.1 Frozen = carry forward last observed value, via the existing baseline [V]

`fit_baseline(series, n_forecast, method="last")` (`:2162`) is precisely
last-value carry-forward: `forecast_val = float(clean[-1])`, then
`np.full(n_forecast, forecast_val)` (`:2206-2208`). It also reports real metrics
on a 15% held-out split (`:2211-2220`), so a frozen variable still appears in the
metrics table with an honest, comparable RMSE instead of vanishing.

`method="last"` rather than `"ema"`: the documented semantic is *carry forward
last value*. EMA would be a different (smoothing) behaviour and would not match
either the docstring or the method name. `n_forecast` is the same quantile scale
already used for `met.forecast` elsewhere (`:2896`), so the record is shaped like
every other record.

### 2.2 One gate, in `_forecast_single_variable` [D]

The gate goes in `_forecast_single_variable` as an early branch, not in
`run_forecasting`. Reasons:
- It is the single funnel every variable passes through, in **both** the parallel
  and sequential paths (`:3557-3587` both call it), so one edit covers both.
- It is a pure function of `(var_name, pre)`, which is exactly why it was
  extracted; the frozen test fits its shape.
- `run_forecasting` has no existing gate, so a gate there would mean new
  plumbing through the Phase-1/Phase-2/Phase-3 split.

### 2.3 Pass the *decision*, not the controller or a key list [D]

`run_forecasting` gains one parameter:

```python
def run_forecasting(cache, variables=None, *, extra_variables=None,
                    model_feature_sets=None, windows=None,
                    survival_controller=None, **existing)
```

and derives, once, near `_fast_tiers`:

```python
_frozen_vars: frozenset[str] = frozenset(
    survival_controller.get_frozen_variables() if survival_controller is not None else []
)
```

then passes `frozen_vars=_frozen_vars` through `_common_kwargs` to
`_forecast_single_variable`.

Rejected alternative: pass an `apply_survival: bool` and re-derive the frozen set
inside each call. The controller is not available inside `_forecast_single_variable`,
and calling `triage_variables()` per variable would recompute a pure function 30
times as well as re-reading the regime. A frozen `frozenset` computed once is
both cheaper and a value, which is what the parallel workers need.

Rejected alternative: pass the controller object itself. That would put a
stateful analysis object inside the parallel map and invite exactly the shared
mutable state the extraction avoided.

### 2.4 Opt-in. This is the load-bearing decision [D]

`survival_controller=None` (the default) must produce **byte-identical** output to
today, and every caller in the repo currently passes nothing —
`operator1/steps/multi_frequency_runner.py:313` calls `run_forecasting(cache)`
with no controller at all.

Consequence, stated plainly: **F09 changes nothing in production until a caller
passes the controller.** That is deliberate. It is the same opt-in discipline as
F15's `lstm_enabled` veto and F03's `ensemble_weights=None`, and the same reason:
a change that alters which variables receive forecasts must be switchable, and
must be provably inert when off, before it is made reachable.

### 2.5 Configuration [D]

The behaviour is `mode: full`-relevant and belongs with the other forecasting
keys:

```yaml
forecasting:
  survival_triage: "off"     # off | frozen   (frozen = enforce the triage)
```

Read as a string, **not** `bool(...)`. This is a lesson this repo already paid
for: `bool("false")` is `True`, so a YAML `survival_triage: "false"` naively
coerced would silently enable the gate. Accepted values are `off`/`false` (off)
and `frozen`/`true`/`on` (on); anything else warns and stays off.

### 2.6 Make the log line true, and count what happened [D]

Today: `frozen=%d vars`. After: the same line plus
`(carried forward, not fitted)` **only when enforcement is on**, and a new
`n_frozen_carried_forward` in the profile dict so the report can distinguish
"classified frozen" from "actually skipped".

Accounting: `n_failed` (`:4000`) sums the five `model_failed_*` flags. A frozen
variable sets none of them, correctly — it did not fail, it was not attempted. To
keep the distinction visible, `ForecastResult` gains:

```python
frozen_carried_forward: list[str] = field(default_factory=list)
frozen_enforced: bool = False
```

`frozen_enforced=False` with a non-empty triage is the honest signature of
"triage classified variables and none were enforced".

### 2.7 Do NOT rescale weights [D]

Dropping the tier5 revenue/pe/ev forecasts from the cascade changes the BMA
input set, which could in principle change the tier weights. It must not: the
weights are a *hierarchy prior* (`hierarchy_weights.py`), not an empirical
allocation over whatever happened to be forecast this run. Rebalancing them on
the count of surviving variables would be a second, unrequested modelling change
and would make the gate's effect unmeasurable. Recorded here so it is not
"fixed" later by accident.

### 2.8 The TODO, resolved rather than deleted [V]

`survival_regime_controller.py:70-72` says tier3 in survival regimes should run a
"reduced" subset (Kalman + baseline only). With frozen = carry-forward, this
becomes partly moot: a *frozen* variable now skips every model, which is a
stronger reduction than the one the TODO asks for. The TODO's remaining scope is
tier3 "active" variables, which still run the full cascade. The comment will be
rewritten to say exactly that, with the frozen half marked done — not removed,
because the tier3 half is still unimplemented and still true.

## PART 3 — Every file that changes

| # | File | Change | Gate |
|---|---|---|---|
| 1 | `operator1/models/forecasting.py` | `run_forecasting(**survival_controller=None)`; derive `_frozen_vars`; add to `_common_kwargs` | imports; signature only |
| 2 | `operator1/models/forecasting.py` | `_forecast_single_variable(*, frozen_vars=frozenset(), ...)`; early carry-forward branch after `fast_tiers` | frozen var yields `baseline_last`, other vars unchanged |
| 3 | `operator1/models/forecasting.py` | read `forecasting.survival_triage` (string-safe); log the effective setting | `"off"` and absent both inert |
| 4 | `operator1/models/forecasting.py` | `ForecastResult.frozen_carried_forward` / `.frozen_enforced`; populate in Phase 3; extend the "complete" log | counts match the triage set |
| 5 | `operator1/stages/stage4_forecasting.py` | pass `survival_controller=state.survival_controller` when config enables it | parity run with the flag off is byte-identical |
| 6 | `operator1/analysis/survival_regime_controller.py` | rewrite the `:70` TODO to state frozen-done / tier3-open | comment only, no code path |
| 7 | `operator1/report/report_generator.py` | one sentence when enforcement is on, naming `n_frozen_carried_forward` | rendered text check |
| 8 | `config/global_config.yml` | `forecasting.survival_triage: "off"` with the full explanation | default preserves today |
| 9 | `tests/test_frozen_enforcement.py` | new; see PART 4 | — |

## PART 4 — Ripple analysis (iterated, not one pass)

### R1. Which numbers move, and which must not [V]
- **Off (default):** every forecast, metric, profile, ledger record, band and HF
  signal identical. Asserted by a parity test on a real cache, not by argument.
- **On:** the six frozen variables' cascades do not run; their reported model
  becomes `baseline_last` with baseline RMSE; their `forecasts` dict entries are
  the carried-forward value. Everything not tier4/5 is untouched.
- **Deliberately unmoved:** tier weights (2.7), `fast_path_excluded` membership,
  the estimator, bands' `cap_mode: dispersion`, Monte Carlo, the HF engine.

### R2. The parallel/sequential split [V]
`_common_kwargs` is splatted into `_forecast_single_variable` in three places
(`:3566` delayed, `:3580`, `:3585`). Adding a key there reaches all three at once.
This is why the parameter is added to `_common_kwargs` rather than passed
positionally — the positional form would need three coordinated edits and would
fail silently-ish if one were missed.

### R3. `_pre_extracted` is unaffected [V]
It is built in Phase 1 for all 30 (post-`available_vars`-filter) variables and I
am **not** changing it. Filtering there would save a little preprocessing but
would break the Phase-3 loop, which iterates `available_vars` and indexes
`_raw_results[var_name]` (`:3592-3593`) — a missing key is a `KeyError`. The gate
targets the expensive part (the model cascade); the pre-extraction is cheap.
Keeping `_pre_extracted` complete also keeps `frozen_carried_forward` derivable.

### R4. `best_metrics.forecast` must be set for the baseline record [V]
F02's fix made `compute_bma_between_model_std` read `ModelMetrics.forecast`, and
`n_real_obs`-style consumers filter on finiteness. The frozen branch must
therefore set `met.forecast = _horizon_values(fcast)` exactly as the fast-ensemble
branch does (`:2896`), or a frozen variable would enter BMA with `forecast=None`
and be silently discarded rather than contributing a carry-forward opinion.

### R5. `fit_baseline(method="last")` returns metrics even for tiny series [V]
`len(clean) == 0` → `baseline_zero` with `fitted` defaulting False; `len(clean) <= 10`
→ no MAE/RMSE (the `> 10` guard at `:2211`). Both are handled: the branch sets
`met.variable`, records the model name from `met.model_name` (so `baseline_zero`
is reported honestly when the column is all-NaN), and never claims a metric that
`fit_baseline` did not compute.

### R6. `zero_obs_vars` must not double-report [V]
`:4014-4019` lists variables with zero non-NaN observations. A frozen all-NaN
variable would appear in both lists. Decision: keep both, because they answer
different questions ("no data" vs "not fitted by policy"), and make the log line
name the frozen ones explicitly so a reader is not left guessing.

### R7. Interaction with `lstm_enabled` (F15) and `mode` [D]
They are independent: F15 vetoes the batched-LSTM step, F09 removes the whole
cascade for specific variables. If both are on, frozen variables are skipped
first, and the F15 log line still reports the mode it overrode. No ordering
subtlety: F15's veto is applied before the loop; F09's is inside it. A test pins
"both on" so a future refactor cannot make one shadow the other.

### R8. Does the gate make the triage *table* testable? [D]
Yes, and that is a stated goal of F09's own gap note. `_TRIAGE_TABLE` currently
cannot be validated because nothing consumes it. After this change a test can flip
a regime, run the cascade, and assert which variables were carried forward —
so the table's entries become observable behaviour instead of a log number.

### R9. Reversibility [D]
One config value and one `None` default. Neither deletes nor renames anything, so
the change can be withdrawn by setting `survival_triage: "off"` — no revert needed.

## PART 5 — Verification
```bash
.venv/bin/python -c "import operator1.models.forecasting, operator1.stages.stage4_forecasting"
.venv/bin/python -m pytest tests/test_frozen_enforcement.py -q
.venv/bin/python -m pytest tests/test_phase6_forecasting.py tests/test_survival_triage_gap.py \
    tests/test_model_forecast_values.py -q
ruff check . && ruff format --check .
# full suite: GitHub CI, never this laptop
```
Acceptance criteria:
1. `survival_controller=None` (or `survival_triage: "off"`, or absent) is
   byte-identical to today on the same cache and seed — asserted, not argued.
2. With enforcement on and a survival regime, exactly the triage's frozen set is
   carried forward, with `model_used == "baseline_last"`, and no member of it
   appears in `model_failed_*`.
3. `frozen_enforced` is `True` **only** when a non-empty frozen set was actually
   skipped, so "enforced but nothing to enforce" is distinguishable from "not
   enforced".
4. `normal` regime → empty frozen set → gate is a no-op even when enabled.
5. The string forms are honoured both ways: `"off"`/`"false"` disable,
   `"frozen"`/`"true"` enable, an unknown value warns and disables.
6. A frozen variable's `ModelMetrics.forecast` is populated (R4), so it reaches
   BMA as a carry-forward value rather than `None`.
7. The `_TRIAGE_TABLE` becomes observable: the test asserts the exact six tier4/5
   names, not a count (R8).

## PART 6 — What this plan does NOT do
- It does not rebalance tier weights (2.7).
- It does not implement the tier3 "reduced subset" half of the TODO (2.8).
- It does not change `_TRIAGE_TABLE`'s contents; only its enforceability.
- It does not enable the gate in production. Every existing caller still sees the
  `None` default until a deliberate decision passes the controller.
- It does not touch `multi_frequency_runner.py:313`, which has no `PipelineState`.
