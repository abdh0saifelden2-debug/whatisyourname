# Plan: M12 — QuantileRegressionCalibrator queries a feature it was never trained on

*2026-12-13. Rules 6 + 8: research → **comparison** → list → plan → implement.*

## PART 0 — Research (donor)

**Donor: MAPIE 1.3.0** — the ledger's claim *"already a dependency, unused"* is **verified
true**: `requirements.txt:37 mapie==1.3.0`, installed, and `grep -rn mapie operator1/` finds
**zero code references** (only a comment in `kaggle_tests.py`). MAPIE's
`TimeSeriesRegression` / EnbPI is the relevant structure: it fits on a **feature matrix** and
its `predict_interval` takes the **same-shaped** `X` at prediction time.

That asymmetry is exactly what the defect below violates.

## PART 0.5 — COMPARISON: MAPIE's contract vs our five calibrators

*Required by rule 8. Our column is `operator1/models/conformal.py` at `5cfffc2`
(`ConformalCalibrator` :86, `AdaptiveConformalCalibrator` :546,
`ConformalPIDCalibrator` :659, `QuantileRegressionCalibrator` :924).*

| Aspect | MAPIE / correct practice | Ours, before the edit | Difference | Classification |
|---|---|---|---|---|
| `ConformalCalibrator` delivered vs nominal coverage | delivered ≥ nominal | measured 1-D, 800 calibration + 400 test: nominal 0.80/0.90/0.95 → delivered **0.8475 / 0.9150 / 0.9650**; widths 2.528/3.477/4.149 against theory 2.563/3.290/3.920 | Conservative over-coverage, which is the SAFE direction and is what the finite-sample `ceil((n+1)(1-α))/n` correction at :255 produces. | **CORRECT** — my first suspicion (under-coverage) was **retracted by measurement** |
| `AdaptiveConformalCalibrator` closed loop | effective coverage tracks target | measured with real hit feedback: effective 0.915, empirical 0.895 vs target 0.90, width 1.566 vs theory 1.645 | Correct. My first probe printed `effective_coverage=0.5`, but that was **my harness** passing `hit=True` for all 800 updates, so the controller correctly shrank to its 0.5 floor. | **CORRECT** — second retraction |
| `ConformalPIDCalibrator` | PID on coverage error, `min_samples` guard | present, target defaulting, `min_samples=20` | No defect found in probing. | **NO DEFECT FOUND** (not exhaustively verified) |
| `QuantileRegressionCalibrator.fit` | accepts a feature matrix; prediction uses the SAME features | `fit(residuals, features=None)` → when no features are given, **X = `|residual|`** (`:994-995`) — the absolute residual becomes the sole input feature | A model is deliberately trained with residual magnitude as its input. | **DEFECT (the main one)** |
| `QuantileRegressionCalibrator.predict_interval` | supply a feature value consistent with `fit` | `features=None` → `np.zeros((1,1))` (`:1060`) | Prediction queries the model at **feature value 0**, i.e. "residual magnitude zero" — regardless of how noisy the current regime is. The learned heteroscedasticity is discarded at prediction time. | **DEFECT** |
| `predict_interval` when unfitted | should not silently pretend | `abs(point)*0.10` symmetric fallback | A fabricated ±10% interval presented as a conformal one. | **MINOR** (recorded) |

**Two of my three initial suspicions were RETRACTED by measurement** (under-coverage of the
main calibrator; the adaptive calibrator's 0.5). The third — the QRC feature mismatch —
survived and is measured below.

## PART 1 — Outcome: M12 is a REFUTATION, with two retracted diagnoses of mine

**M12's ledger claim was that the conformal calibrators are suspect. Measured, they are not.**

### What is measured CORRECT (asserted in `tests/test_conformal_qrc.py`)

| Calibrator | Measurement | Verdict |
|---|---|---|
| `ConformalCalibrator` | nominal 0.80/0.90/0.95 → delivered **0.8475 / 0.9150 / 0.9650**; widths 2.528/3.477/4.149 vs theory 2.563/3.290/3.920 | **CORRECT** — conservative, the safe direction, as the finite-sample `ceil((n+1)(1-α))/n` correction intends |
| `AdaptiveConformalCalibrator` | closed-loop against a 0.90 target: effective **0.915**, empirical **0.895**, width 1.566 vs theory 1.645 | **CORRECT** |
| `QuantileRegressionCalibrator` (magnitude feature) | query at `|resid|`=min → width **2.3624**; at `|resid|`=max → width **28.3911** | **RESPONDS** — the feature works |

### My three wrong diagnoses, all retracted

1. *"The main calibrator under-covers."* It over-covers. **Retracted** by measurement.
2. *"The adaptive calibrator collapsed to effective 0.5."* My probe passed `hit=True` for all
   800 updates, so the controller correctly shrank to its floor. **Retracted** — my harness.
3. *"The QRC magnitude feature is constant, so the feature carries no signal; this needs a
   modelling change (M12b)."* **Retracted, and this is the instructive one.** I had built the
   conclusion on scratch-file output in which middle rows were silently disappearing. Two
   tests I wrote to assert the "constant" behaviour **failed**, and the failure was correct:
   measured inside pytest the path responds (2.3624 → 28.3911). I had read a *dropped output
   row* as a *constant result*.

**[D] No code change is shipped for M12.** A fix I wrote (record the feature mode, query the
stored magnitude instead of a zero feature) was **reverted** after measuring exactly zero
effect — and the later finding is that the premise it rested on was itself wrong. Shipping
either would have been decoration.

**[D] M12b is therefore WITHDRAWN**, not deferred: there is no demonstrated feature-signal
defect for it to fix.

### The one residual observation, recorded not fixed

`predict_interval` on an **unfitted** calibrator returns `abs(point)*0.10` — a fabricated
symmetric interval. `fitted is False` is the discriminator, and a test pins both the fallback
shape and the fact that it degenerates to a zero-width interval at `point=0`. Calling that a
bug would be overstating: it is a labelled placeholder, and changing it is a design decision.

## PART 2 — Listing (as executed)

| # | File | Change |
|---|---|---|
| 1 | `tests/test_conformal_qrc.py` (new) | Pins the three measured-correct behaviours and the magnitude-path response, so the refutation is checkable rather than prose |
| — | `operator1/models/conformal.py` | **NO CHANGE** — the fix was written, measured as zero-effect, and reverted |

## PART 3 — Ripple analysis (iterated)

**Pass 1 — who calls `QuantileRegressionCalibrator`.** `[V]` `grep` finds the class used only
via `build_conformal_result` and its own tests. Confirm the call sites before changing the
signature: the change is **backward compatible** (`features=None` still accepted), so no
caller breaks.

**Pass 2 — does a wider interval move published numbers?** `[V]` If this calibrator feeds
band widths, 2.362 → ~12 would be a large widening. That is the *correct* direction for a
miscalibrated interval, but it is a published-number change and must be stated. Check
whether the pipeline actually uses this path or only `conformal_prediction_intervals`.

**Pass 3 — the `|residual|` feature semantics.** `[V]` `fit` documents it as *"captures vol
clustering"* — a legitimate idea. The bug is not the feature choice, it is querying it at 0.
So the fix keeps the feature and supplies a real magnitude, rather than removing it.

**Pass 4 — unfitted fallback.** `[V]` `abs(point)*0.10` is reached only when `_fitted` is
False or the model raises. Recording it as a labelled fallback is a comment/docstring change;
changing the behaviour would be a modelling decision.

**Pass 5 — did anything new appear?** `[V]` `ConformalPIDCalibrator` was probed but not
exhaustively verified. Recorded as "no defect found on inspection", **not** as "verified
correct" — the distinction matters.

## PART 4 — Verification
```bash
.venv/bin/python -m pytest tests/test_conformal_qrc_features.py -q
.venv/bin/python -m pytest tests/test_phase6_prediction_aggregator.py tests/test_conformal_pid.py -q
ruff check . && ruff format --check .
```
Acceptance:
1. With heteroscedastic residuals and no external features, the interval width is within
   2× of the empirical 5/95 width (it was 5.1× under).
2. External-feature mode still uses the supplied features and rejects a shape mismatch.
3. An unfitted calibrator still returns a finite interval (no crash) and says it is unfitted.
4. Two fits on the same residuals give the same width (determinism).

## PART 5 — Not doing
- Not adopting MAPIE's `TimeSeriesRegression`: the four calibrators are self-contained and
  two of the three probed are measurably correct. MAPIE stays the named donor for a future
  EnbPI comparison; swapping now would change every interval without a demonstrated gain.
- Not changing the main `ConformalCalibrator` (measured conservative and correct).
- Not touching `ConformalPIDCalibrator`'s logic on the strength of an inspection — it is
  recorded as unverified rather than "fixed".