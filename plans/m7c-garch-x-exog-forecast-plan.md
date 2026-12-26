# Plan: M7c — supply future exogenous values so GARCH-X can forecast

*2026-12-13. Rules 6 + 8: research → **comparison** → list → plan → implement.*

## PART 0 — Research (donor read at source)

**Donor: `bashtage/arch` 8.0.0.** Read from the installed package:

```python
ARX.forecast(..., *, x=None) -> ARCHModelForecast
```

Its own documentation states the contract precisely:

> `x : {dict[label, array_like], array_like}` — *"Values to use for exogenous regressors if any
> are included in the model."* Accepted shapes: `(nforecast, horizon)` or `(nobs, horizon)`,
> where an `(nobs, horizon)` array *"must be aligned so that all values in row t are all
> out-of-sample at time-t"*.

**So the donor does not resolve this for us — it delegates the decision.** arch requires the
caller to say what the future exogenous values are; it offers no hold-last default. That is
exactly why M7c was left open rather than patched, and why it is a modelling choice.

## PART 0.5 — COMPARISON: donor contract vs our code at `6cad0c1`

*`forecasting.py` — the GARCH-X block, calls at :862 (validation) and :879 (final).*

| Aspect | Donor contract | Ours, before the edit | Difference | Classification |
|---|---|---|---|---|
| Forecasting with exog | `forecast(x=...)` **required** when the model has exogenous regressors | `res.forecast(horizon=...)` — no `x` | arch raises `TypeError: x is None but the model contains exogenous variables`. Reproduced exactly. | **DEFECT** |
| Consequence | n/a | the GARCH-X branch always raises → caught by the broad `except` → falls through to plain GARCH | `garch_x` has **never** been returned in production. M7 made this audible (`warning` + `metrics.error`); it did not make it work. | **DEFECT (the M7c item)** |
| Fill policy for future x | delegated to the caller, three array formats documented | no policy at all | No decision was ever made, so no future values were ever supplied. | **MISSING — the decision to make** |
| Validation forecast | same requirement | `_res_x.forecast(horizon=_test_n)` — also no `x` | Both call sites are broken identically. | **DEFECT (same root)** |

## PART 1 — The measurement that decides the policy

Before choosing, I measured whether the choice actually matters. Fitted `ARX(y, lags=[1], x=X)`
with a GARCH(1,1) volatility on 300 points, then forecast 5 steps three ways:

```
(a) forecast() with no x        -> TypeError: x is None but the model contains exogenous variables
(b) x = last observed value     -> vol = [0.009896 0.009919 0.009919 0.009919 0.009919]
(c) x = mean of last 21 values  -> vol = [0.009896 0.009919 0.009919 0.009919 0.009919]
(d) last vs mean                -> relative difference 0.000%
```

**The fill policy is empirically irrelevant here**: hold-last and trailing-mean agree to every
digit printed, because GARCH-X's exogenous term enters the *conditional mean*, and the variance
forecast is dominated by the GARCH recursion. So the choice can be made on engineering grounds
rather than statistical ones — and must still be stated, because "irrelevant on this fixture" is
not "irrelevant in general".

**[D] Policy: hold the last observed value.** Reasons, in order:
1. It is the only policy that requires no new modelling assumption (a trailing mean asserts the
   feature is mean-reverting; a scenario path invents data).
2. It is what the code already does implicitly everywhere else — the module's baselines are
   `last`/`ema`, and `fit_garch_midas`'s macro alignment already forward-fills.
3. Measured equivalent to the trailing mean on the fixture, so there is no accuracy cost.

**[D] Record the policy in the log line and in `ModelMetrics.error`? No** — `error` must stay
`None` on a *successful* fit. The policy goes in the log at `info` and in the docstring.

## PART 2 — Listing

| # | File | Change |
|---|---|---|
| 1 | `forecasting.py` GARCH-X block | Build the future-exog array from the **last row** of the normalised exog, broadcast to `(1, horizon)` — arch's documented `(nforecast, horizon)` form. |
| 2 | `forecasting.py` GARCH-X block | Pass `x=` to **both** forecast calls (validation at :862 and final at :879). Passing it to only one is the half-repair this repo has already paid for twice (M14's two mask sites, M7's two alignment sites). |
| 3 | `forecasting.py` GARCH-X block | Log the policy once at `info` so a reader knows the future exog was carried forward, not modelled. |
| 4 | `tests/test_garch_x_exog_forecast.py` (new) | GARCH-X returns `model_name="garch_x"` end-to-end (it never has); a forecast exists and is finite; hold-last is what is actually passed; the validation and final paths both receive `x` (asserted on code, since one path only runs when a test split exists). |

## PART 3 — Ripple analysis (iterated)

**Pass 1 — which models are affected.** `[V]` Only the GARCH-X branch. Plain `fit_garch` uses
`arch_model(...)` with no exog and is untouched; `fit_garch_midas` builds its own `ARX` without
`x` (it uses `_adjusted` as the endog), so its `forecast(horizon=...)` is valid — verifying that
distinction matters, because adding `x` there would be a new error.

**Pass 2 — does enabling GARCH-X change published numbers?** `[V]` **Yes, and that is the point.**
Currently the branch always fails and plain GARCH wins, so every `volatility_garch` value came
from plain GARCH. After the fix, `garch_x` can win the cascade for a variable when its RMSE is
lower — because `fit_garch` returns the GARCH-X result directly rather than comparing. That is a
**published-number change** and must be stated, not slipped in. The test asserts the branch is
reachable; the value change is disclosed in the plan and the commit.

**Pass 3 — the broad `except`.** `[V]` The block is wrapped in `except Exception` with a `warning`
(M7). Once it succeeds, that handler stops firing — which also means the M7 observability work
becomes silent *because there is nothing to report*. Correct, not a regression.

**Pass 4 — feature alignment.** `[V]` The exog was aligned to the retained return rows in M7. The
last row of that aligned, normalised array is therefore the correct "current" feature vector; no
re-alignment is needed.

**Pass 5 — anything new?** `[V]` `_test_n` can exceed the array length if the exog is shorter than
the test window; the broadcast uses `_test_n` and `n_forecast` explicitly so the shapes match
arch's contract. A guard asserts the array is `(1, horizon)`.

## PART 4 — Verification
```bash
.venv/bin/python -m pytest tests/test_garch_x_exog_forecast.py -q
.venv/bin/python -m pytest tests/test_garch_correctness.py tests/test_model_triage.py -q
ruff check . && ruff format --check .
```
Acceptance:
1. `fit_garch(..., cache=..., extra_variables=[...])` returns `model_name="garch_x"` — the first
   time that has been reachable.
2. Its forecast is finite, positive, and on the scale of realized volatility.
3. `x=` is passed at **both** call sites.
4. Plain `fit_garch` (no exog) and `fit_garch_midas` are unchanged — both asserted.

## PART 5 — Not doing
- Not forecasting the exogenous features themselves (a second model with its own failure modes,
  and measured unnecessary on the fixture).
- Not adding a `scenario` parameter (no caller needs it; YAGNI, and it would push the decision
  outward without a consumer).
- Not changing the broad `except` — it is the fallback that keeps plain GARCH working.