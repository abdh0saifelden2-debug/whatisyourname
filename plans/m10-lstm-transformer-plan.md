# Plan: M10 — LSTM / Transformer

*2026-12-13. Rules 6 + 8: research → **comparison** → list → plan → implement.*

## PART 0 — Research (donor + environment)

**Donor: Qlib `qlib/contrib/model/pytorch_lstm.py` / `pytorch_transformer.py`.** The ledger
records these as *"already borrowed (early stopping, grad clip)"*. Read here from source
for the early-stopping shape: a validation split, per-epoch loss tracking, `patience`
countdown, restore-best-weights, and `clip_grad_norm_`.

**Environment fact that shapes this entire pass — `[V]` measured, not assumed:**

```
torch      ABSENT
torch.nn   ABSENT
```

Torch is **not installed** in this environment, and `ImportError` is the branch every
neural path takes. So:
- `fit_lstm` → `_fit_linear_fallback`
- `fit_transformer` → `_fit_linear_fallback`, renamed `transformer_fallback`
- `fit_batched_lstm` → returns `{}` and the cascade logs *"PyTorch not available -- skipping
  batched LSTM"*

**Consequence for scope, stated plainly — and CORRECTED after CI caught me:**

My first version of this section said the neural *networks* are "not testable in this
environment at all" and that any claim about weights / early stopping / gradient clipping
would be untested inference. That was true of **this laptop** and **wrong as a general
claim**. CI installs `requirements.txt`, which pins `torch==2.10.0` at line 57 (and
`requirements/stage3-deeplearning.txt:5`), so **the network path runs in CI**. The M10 test
that asserted `TORCH_PRESENT is False` failed there — correctly — which is how the error was
caught rather than shipped.

The honest statement:
- **Laptop (torch absent):** every neural path takes its `ImportError` branch; what executes
  is the *fallback contract*, which is what this pass audits.
- **CI (torch present):** `fit_lstm` / `fit_transformer` / `fit_batched_lstm` run the actual
  networks, so the internals **are** verifiable there — via
  `tests/test_early_stopping_uses_holdout.py`, which already exists and parametrises across
  all three.

So this pass audits the contract and the fallbacks (locally verifiable), and records the
network internals as **verified only in CI**, not as unverifiable in general.

## PART 0.5 — COMPARISON: donor vs our code as it stood before the edit

*Required by rule 8. Our column is `operator1/models/forecasting.py` at `931e211` —
`fit_lstm` at :1348, `fit_transformer` at :1570, `_fit_linear_fallback` at :1897,
`fit_batched_lstm` at :2654.*

| Aspect | Donor Qlib | Ours, before the edit | Difference | Classification |
|---|---|---|---|---|
| Return contract | `BaseModel.predict` → a prediction array | `fit_lstm` returns `(array, ModelMetrics)`; **`fit_transformer` returns a `ForecastResult`** | Inconsistent between our own two models. **But** `fit_transformer`'s shape is the contract its callers and tests already use (`tests/test_phase_c_modules.py` unpacks it as a `ForecastResult`; `model_probe` treats it as one). | **NOT A DEFECT — my first reading said "inconsistent contract"; retracted after reading the callers** |
| Torch-absent fallback | n/a (Qlib requires torch) | `fit_lstm` builds `metrics` with `error="PyTorch not installed"` then calls `_fit_linear_fallback`, **discarding that object**; the caller receives the fallback's metrics with `error=None` | The reason is lost. Measured: `model_name='gradient_boosting'`, `fitted=True`, `error=None`. | **DEFECT (observability)** |
| Fallback naming | n/a | `_fit_linear_fallback` emits `model_name="gradient_boosting"` or `"linear_regression"` | — | See next row |
| **Name used by long-horizon dispatch** | n/a | `_ar_models` lists `"lstm_fallback_gbm"` and `"lstm_fallback_lr"` — names **nothing emits**. `[V]` `grep '"lstm_fallback_gbm"'` matches **only** that set literal. | Two entries never match. So a variable whose winner is the LSTM fallback is **not** given the long-horizon tree model, while `"lstm"` (an attempt that cannot succeed here) *is* listed. | **DEFECT (dead set entries)** |
| `fit_batched_lstm` torch-absent | n/a | `return {}` + a WARNING | Honest and correct: an empty dict means "no forecasts", not "a model ran". | **CORRECT** |
| `fit_transformer` fallback naming | n/a | renames to `"transformer_fallback"` | Handled by the same fix as the LSTM fallback. | **DEFECT (same root)** |
| Early stopping / grad clip | validation split + patience + restore-best + `clip_grad_norm_` | tests/test_early_stopping_uses_holdout.py exists to assert it across `fit_lstm`, `fit_transformer`, `fit_batched_lstm` | Cannot be verified here (no torch). The test exists and is skipped/absent locally; CI is the only place it could run and torch is not in requirements either. | **UNVERIFIABLE in this environment — recorded, not claimed** |

**What the comparison changed:** my first two readings were "`fit_transformer` breaks the
`fit_*` contract" and "the LSTM returns a bare array". Both were wrong — `fit_transformer`'s
`ForecastResult` is the tested contract, and `fit_batched_lstm`'s `{}` is correct. What
survives is an **observability** defect and a **dead set-entry** defect, both verifiable
without torch.

## PART 1 — The defects that survive measurement

### 1.1 The fallback's reason is discarded `[V]`

```
fit_lstm: model_name='gradient_boosting'  fitted=True  error=None
```
The caller cannot tell a genuine GradientBoosting model from an LSTM that never ran.

### 1.2 `_ar_models` contains two names nothing emits `[V]`

```
"lstm_fallback_gbm",   <- grep: only this literal exists
"lstm_fallback_lr",    <- grep: only this literal exists
```
while the names actually produced — `"gradient_boosting"`, `"linear_regression"`,
`"transformer_fallback"` — are absent from the set.

## PART 2 — Listing

| # | File | Change |
|---|---|---|
| 1 | `forecasting.py` `_fit_linear_fallback` | Accept `reason: str \| None` and record it on the returned metrics, exactly as M8 did for the VAR/AR(1) fallback. |
| 2 | `forecasting.py` `fit_lstm` | Pass the discarded reason into the fallback (both call sites). |
| 3 | `forecasting.py` `fit_transformer` | Record the reason on the `ForecastResult`'s metrics rather than only on the unused local. |
| 4 | `forecasting.py` `_ar_models` | Replace the two dead entries with the names actually emitted, keeping `"lstm"` (an attempted model) as well. |
| 5 | `tests/test_neural_fallbacks.py` (new) | The reason survives; the emitted names are the ones `_ar_models` contains; `fit_batched_lstm` returns `{}` with no fabricated forecast; `fit_transformer` still returns a `ForecastResult`. |

## PART 3 — Ripple analysis (iterated)

**Pass 1 — who reads `metrics.error` from `fit_lstm`.** `[V]` the cascade sets
`model_failed_lstm = True` only when `fcast is None`; a working fallback prevents that, so
the reason must ride on the record (identical to M8's finding).

**Pass 2 — does adding `"gradient_boosting"` to `_ar_models` change published numbers?**
`[V]` It can: a variable won by `gradient_boosting` would now also receive a long-horizon
tree forecast, which the code stores as a *secondary channel* only when the primary has no
value for that label. So the change can populate a long-horizon entry that was previously
empty. That is the *intended* behaviour of the set, but it is a behaviour change and must be
said out loud rather than slipped in.

**Pass 3 — `test_phase6_forecasting.py:407` already lists the emitted names.**
`[V]` `("lstm", "gradient_boosting", "linear_regression")` — so the repo's own test agrees
with the emitted names, and `_ar_models` is the outlier. Strong evidence the set entries are
the bug.

**Pass 4 — `fit_transformer`'s local `metrics`.** `[V]` it is created and never returned on
the torch-absent path, so recording the reason on the *fallback's* metrics is the only way
it reaches anyone.

**Pass 5 — anything new?** `[V]` `fit_batched_lstm` returns `{}` and the cascade's
`model_failed_lstm` flag is untouched by it; correct. No new files.

## PART 4 — Verification
```bash
.venv/bin/python -m pytest tests/test_neural_fallbacks.py -q
.venv/bin/python -m pytest tests/test_phase6_forecasting.py tests/test_phase_c_modules.py -q
ruff check . && ruff format --check .
```
Acceptance:
1. `fit_lstm` with no torch returns `model_name="gradient_boosting"` **and** a non-empty
   `error` naming PyTorch.
2. `fit_transformer` with no torch likewise, inside its `ForecastResult`.
3. Every name `_ar_models` contains is either a model we attempt or a name the fallbacks
   actually emit — asserted by set comparison against the source, not by eye.
4. `fit_batched_lstm` returns `{}` (not None, not a fabricated forecast) with torch absent.

## PART 5 — Not doing (revised)
- Not installing torch (environment decision, not mine to take, and it would not change the
  fallback contract).
- Not changing `fit_transformer`'s `ForecastResult` return (it is the tested contract).
- Not asserting anything about network weights, early stopping or gradient clipping **from
  this laptop**: there is no torch here. Those are exercised in CI by
  `tests/test_early_stopping_uses_holdout.py` (which parametrises over fit_lstm,
  fit_transformer and fit_batched_lstm), and that is the correct venue for them — not a
  reason to call them unverifiable.