# Plan: M7 — GARCH / GARCH-MIDAS

*2026-12-13. Rule 6 + rule 8: research → **comparison** → list → plan → implement.*

## PART 0 — Research (donor read at source)

**Donor: `bashtage/arch`** — already the dependency (`arch` 8.0.0, confirmed by version
probe when M3 was fixed). Sources read in `$ALPHACODE_SCRATCH_DIR/expertise/arch/`:

| File / symbol | What it establishes |
|---|---|
| `arch/univariate/volatility.py:1463` `class GARCH(VolatilityProcess)` | `GARCH` is a **volatility process** attached to a mean model. Documented to cover ARCH(p), GARCH(p,q), GJR-GARCH(p,o,q), AVARCH, AVGARCH, TARCH, and arbitrary powers. |
| `arch/univariate/volatility.py:2271` `class MIDASHyperbolic(VolatilityProcess)` | the actual MIDAS process: `m` = maximum lag length, `asym` = asymmetric term. **This is the donor for GARCH-MIDAS, and we do not use it.** |
| `arch_model(...)` | the documented convenience wrapper: `vol=`, `p=`, `q=`, `mean=`, `rescale=`. |

## PART 0.5 — COMPARISON: donor vs our code as it stood before the edit

*Required by rule 8. Our column is read from `operator1/models/forecasting.py` at
`5497ac7` — `fit_garch` at :743, `fit_garch_midas` at :935.*

### M7a — `fit_garch`

| Aspect | Donor `arch` | Ours, before the edit | Difference | Classification |
|---|---|---|---|---|
| Which forecast attribute | `arch_model(...).fit().forecast(h).variance` is the conditional variance forecast | reads `.variance` | **Correct here.** Measured: implied vol 0.005448 vs last \|r\| 0.005895. Important contrast with M3: for HARX the *volatility process* was constant, so `.variance` degenerated to `sigma2`; for GARCH the process models variance, so `.variance` **is** the forecast. | **CORRECT — do not "fix"** |
| Scaling for stability | `rescale=False` documented; caller may scale | `clean * 100.0` then `/100.0` to return | Round-trips correctly. | **CORRECT** |
| Validation target | n/a | `vol_actual = np.abs(test) / 100.0` scored against σ̂ | `E|r| = σ√(2/π) = 0.798σ`, so a *perfect* σ forecast still scores a residual of ≈0.60σ. Understates skill by construction but is the standard noisy proxy (Patton/Corsi use it). | **DELIBERATE — document, don't change** |
| NaN handling | `arch_model` raises on NaN in endog | `clean = returns[~np.isnan(returns)]` | Compacts. For GARCH this is defensible (arch genuinely rejects NaN), unlike Kalman where the donor supports gaps. | **ACCEPTABLE — different donor contract** |
| Split/refit pattern | n/a | train fit → validate → full refit → forecast | Same pattern as Kalman; correct. | **CORRECT** |
| **GARCH-X exog alignment** | `ARX(..., x=...)` requires `x` row-aligned with `y` | `_exog = cache[_exog_cols].iloc[-len(clean):]` while `clean` is the **compacted** return array | **MISALIGNED.** Measured with 2 interior gaps over 100 rows: **69 of 98** exog positions pair a feature value with the wrong return. Same class as M6. | **DEFECT** |
| GARCH-X silent fallback | n/a | the whole GARCH-X block is `except Exception: logger.debug(...)` then falls through to plain GARCH | A defect in the GARCH-X path is invisible: the run reports `garch`, never `garch_x`, and nothing says why. | **DEFECT (observability)** |

### M7b — `fit_garch_midas`

| Aspect | Donor `arch` | Ours, before the edit | Difference | Classification |
|---|---|---|---|---|
| Composition | `MIDASHyperbolic` gives the long-run component inside the volatility process | hand-rolled: Ridge regression of realized variance on macro → `tau`, then GARCH on `scaled/sqrt(tau)` | Ours is not the donor's structure at all. | **OUT OF SCOPE to re-architect now** (see below) |
| **Units of the composition** | n/a | `_short_var = variance/1e4`, `_long = tau/1e4`, then `sqrt(_short_var * _long)` | **DOUBLE-DIVIDED.** Both factors are already in *percent²*, so the product carries 1e-8 under the root where 1e-4 belongs. Measured: result **1.02e-04** against a true vol of 0.0079 — **78× too small**. Correct form `sqrt(short_pct2 * tau_pct2)/100` gives 0.010221 vs true 0.007929. | **DEFECT** |
| Validation | n/a | `np.full(len(test), vol_forecasts[0])` scored against `|test|` | Constant predictor, so the reported MAE is a forecast-quality statement about a flat line. Also the `\|test\|` proxy issue above. | **DEFECT (weak metric)** |
| Fallback | n/a | `fit_garch(returns, n_forecast)` on four separate conditions | Correct shape, but the *reason* is logged at DEBUG. | **DEFECT (observability)** |
| `fillna(method="ffill")` | n/a | line 994 | Deprecated in pandas 2.3.3 — measured warning: *"Series.fillna with 'method' is deprecated and will raise in a future version. Use obj.ffill()"*. | **DEFECT (will break)** |
| `_rv_clean` length vs `_X` | n/a | `_X = _macro_aligned.values[-len(_rv_clean):]` paired with `_y = _rv_clean` | Lengths are forced to match by slicing, but the *timestamps* need not correspond after the `rolling(21)` dropna. Not separately measured; folding it into the alignment fix. | **SUSPECT — will be measured** |

**What the comparison changed about the plan.** The single most important line is the
first one: `.variance` is **correct** for GARCH. M3's lesson (`.variance` was `sigma2`
for HARX) is *model-specific*, and applying it mechanically to GARCH would have broken a
working model. That is exactly the value rule 8 was added for, and it is recorded so the
mistake cannot be repeated in either direction.

Second: the midas function is **not** a port of the donor. Replacing it with
`MIDASHyperbolic` is the correct long-term move but it is a re-architecture, not a fix,
and it would change every published volatility number. So this plan fixes the arithmetic
that is provably wrong (unit error, alignment, deprecation) and defers the re-architecture
with the donor named — a decision written down rather than silently taken.

## PART 1 — Listing

| # | File | Change |
|---|---|---|
| 1 | `forecasting.py` `fit_garch` | Align GARCH-X exog to the **same rows** as the compacted returns (build the aligned frame from a boolean mask, not `iloc[-n:]`). |
| 2 | `forecasting.py` `fit_garch` | Log GARCH-X failure at `warning` with the reason, and record it on the returned metrics, so a silent fallback is visible. |
| 3 | `forecasting.py` `fit_garch_midas` | Fix the unit composition: `sqrt(short_pct2 * tau_pct2) / 100`. |
| 4 | `forecasting.py` `fit_garch_midas` | Replace `fillna(method="ffill")` with `.ffill()`. |
| 5 | `forecasting.py` `fit_garch_midas` | Replace the constant-predictor validation with a proper multi-step comparison (score each step against its own \|r\|). |
| 6 | `tests/test_garch_correctness.py` (new) | Unit-composition magnitude test (the 78× bug), exog alignment test, deprecation test, and a NON-regression test that `.variance` is still used for GARCH. |

## PART 1.5 — A defect that only became visible after fix 4 (new finding)

Making the GARCH-X fallback audible immediately exposed a **separate, latent bug** in that
path, and it is left OPEN deliberately rather than patched blind:

```
x is None but the model contains exogenous variables. You must provide expected
values to use for the exogenous variables to construct forecasts.
```

Cause: `ARX(y, x=X).fit().forecast(horizon=n)` cannot forecast without **future** values of
`x`. The GARCH-X block calls `.forecast(...)` with no `x=`, so the path can never produce a
forecast — it raises, the old `except: logger.debug` swallowed it, and `garch_x` has
therefore never once been returned in production.

**[D] Not fixed here**, for the reason the standings rule demands: supplying future exog
requires a decision about *where* those values come from (hold the last value? forecast
them? use a scenario path?), and each choice is a modelling decision with its own
before/after gate. Fabricating a plausible `x` to make the code run would be exactly the
"structure without wiring is decoration" failure the Monte Carlo review named. It is
recorded as **M7c / OPEN** with the donor (`arch.univariate.ARX`) and the exact error, so the
next pass starts from evidence instead of rediscovering it.

What fix 4 buys even so: the failure is now a `WARNING` and a `metrics.error` string, so the
run reports `garch` **and why it is not `garch_x`** — no longer indistinguishable from
"no exogenous features were usable".

## PART 2 — Ripple analysis (iterated)

**Pass 1 — who consumes GARCH output.** `[V]` `volatility_21d`/`volatility_garch` feed the
band widths via `conditional_sigma`-adjacent paths, `model_diagnostics` compares
expected-vs-actual, and the profile reports `volatility_garch_midas`. A 78×-too-small
midas number is therefore a published number, not an internal one.

**Pass 2 — does fixing the midas units break a caller?** `[V]` The value is only ever read
as a volatility level; nothing divides by it. So correcting 1.02e-04 → ~1.0e-02 changes a
published number to a correct one and cannot make a downstream ratio explode.

**Pass 3 — GARCH-X alignment fix and the `len(clean) == len(_exog)` guard.** `[V]` The guard
at :802 requires equal lengths; building `_exog` from the mask keeps that true *and* makes
the rows correspond. Without interior NaN the mask is all-True and `iloc[-n:]` is identical,
so the no-gap path stays byte-identical.

**Pass 4 — the 1e4 factor in `fit_garch` proper.** `[V]` `scaled = clean*100`, `sqrt(var)/100`
— one factor of 100 in, one out. Correct. Only `fit_garch_midas` double-divides. Verified by
reading both, not by analogy.

**Pass 5 — midas validation change.** `[V]` `_compute_metrics` masks NaN and compares
aligned arrays; scoring step-by-step against `|test|` requires equal lengths, which
`_short_var[:n]` and `test[:n]` give.

**Pass 6 — anything new?** `[V]` `fit_garch_midas` is called from the A3 block in
`run_forecasting` (`warning` on a broad except). Fixing the deprecation removes a
future break there. No new files beyond the test.

## PART 3 — Verification
```bash
.venv/bin/python -m pytest tests/test_garch_correctness.py -q
.venv/bin/python -m pytest tests/test_phase6_forecasting.py tests/test_kalman_nan.py -q
ruff check . && ruff format --check .
```
Acceptance:
1. GARCH-MIDAS output is on the same order as actual volatility (not 78× small): a
   600-point synthetic with known vol must land within a factor of ~3.
2. With no NaN in the returns, the GARCH-X exog window is row-identical to before
   (non-destruction).
3. With interior NaN, exog rows correspond to the retained return rows (the alignment fix).
4. No `fillna(method=)` remains anywhere in the repo.
5. GARCH still reads `.variance` — a test asserts this explicitly, so a future
   "consistency" edit that switches it to `.mean` (correct for HARX) fails loudly.

## PART 4 — Not doing
- Not replacing the hand-rolled midas with `MIDASHyperbolic` (re-architecture; would move
  every published volatility number; donor named above for the follow-up).
- Not changing `fit_garch`'s NaN compaction (arch genuinely requires finite endog).
- Not changing the `|r|` validation proxy in `fit_garch` (standard, and documented now).