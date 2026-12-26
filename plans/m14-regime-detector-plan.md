# Plan: M14 — one missing optional column silently disables regime detection

*2026-12-13. Rules 6 + 8: research → **comparison** → list → plan → implement.*

## PART 0 — Research (donor read at source)

**Donors:** `hmmlearn` 0.3.3 (installed) and `ruptures` (PELT, installed).

| Read | Finding |
|---|---|
| `GaussianHMM.__init__` | `n_components`, `covariance_type`, `min_covar=0.001`, `n_iter=10`, `tol`, `params='stmc'`, `init_params='stmc'`, `implementation='log'`. We pass `n_components`, `covariance_type`, `n_iter=200`, `random_state` — the substantive ones. |
| **NaN contract, executed** | `GaussianHMM.fit(X)` with any NaN raises **`ValueError: Input contains NaN`**. Confirmed on a 200×2 matrix with 1-in-10 NaN. So hmmlearn **cannot** take NaN, and dropping incomplete rows is the correct adaptation — not the defect. |
| Convergence | `monitor_.converged` is the donor's own convergence flag; our code ignores it (see the comparison). |

**So the NaN-dropping is correct. The defect is what happens next when dropping removes
*everything*.**

## PART 0.5 — COMPARISON: donor contract vs our code at `c7bc4d2`

*`regime_detector.py`: `fit_hmm` :151, the feature build at :180-189, `fit_gmm` :267, and the
orchestrator's feature extraction at :666-694.*

| Aspect | hmmlearn/ruptures | Ours, before the edit | Difference | Classification |
|---|---|---|---|---|
| NaN handling | `fit` raises on NaN | `valid_mask = ~isnan(X).any(axis=1)`, drop rows | Forced and correct: the donor accepts no NaN. | **CORRECT** |
| **Missing-column fallback** | n/a | `volatility = cache[vol_col].values if vol_col in cache.columns else np.full(len(cache), nan)` | An absent optional column becomes **all-NaN**, so the conjunction mask eliminates **every** row. Measured: `X_clean = 0` of 400. | **DEFECT** |
| **Error message** | n/a | `f"Insufficient observations for HMM (0 < 60) -- skipping"` | Blames a **data shortage** when 400 valid returns were present. Misdiagnoses the cause, so an operator cannot act on it. | **DEFECT (same root, worse symptom)** |
| `min_covar` | default `0.001` | not passed; we hand-roll jitter `N(0, 1e-6)` to avoid singular covariances | The donor has a **documented knob for exactly this**. Our jitter is a workaround that also perturbs the data. | **SUSPECT — prefer the donor's knob** |
| Convergence | `monitor_.converged` exposed | never read | A non-converged fit is reported as `fitted=True` with confidence. | **DEFECT (observability)** |
| GMM feature | n/a | `X = returns[~isnan(returns)].reshape(-1,1)` — **returns only** | GMM does not use volatility at all, so it is unaffected by the missing column. **Measured: gmm `fitted=True` in both cases.** | **CORRECT — my earlier claim that it silently degraded was WRONG; retracted.** |
| PELT/BCP | n/a | not printed in my measurement output | **Not a defect.** `pelt`/`bcp` have no `regime_*` column to count, so my probe printed nothing for them; they are `fitted=True` in both cases. **Retracted.** | **NOT A DEFECT** |

**What the comparison changed:** my two supplementary claims ("pelt/bcp failed too", "gmm
silently degraded") were **artifacts of my probe printing nothing for methods with no regime
column**. The only real defect is the HMM's all-NaN volatility path and its misleading message.

## PART 1 — The defect, measured

```
WITH volatility_21d     ->  hmm fitted=True   distinct regime_hmm=2
WITHOUT volatility_21d  ->  hmm fitted=False  distinct regime_hmm=0
        error='Insufficient observations for HMM (0 < 60) -- skipping'
```

400 rows, 400 valid returns, 0 usable rows reported. One absent optional column disables the
regime detector, and the message misdirects toward the data.

## PART 2 — Listing

| # | File | Change |
|---|---|---|
| 1 | `regime_detector.py` `fit_hmm` | When the volatility feature is unusable (absent, or dropping it would leave too few rows), fall back to a **returns-only** HMM rather than returning nothing — the same degradation the donor's flexibility allows and that `fit_gmm` already does. Record which feature set was used. |
| 2 | `regime_detector.py` `fit_hmm` | Make the refusal message **name the actual cause** ("volatility feature unusable / no overlapping rows"), not "insufficient observations". |
| 3 | `regime_detector.py` `fit_hmm` | Pass the donor's `min_covar` instead of injecting `N(0, 1e-6)` jitter into the observations; keep the full→diag covariance fallback (that part is correct). |
| 4 | `regime_detector.py` `fit_hmm` | Record `model.monitor_.converged` on the result so a non-converged fit is visible. |
| 5 | `tests/test_regime_detector.py` (new) | The defect: without `volatility_21d`, the HMM must still produce ≥2 regimes from a planted 10× vol swing, and no error. Plus: the message names the cause when it genuinely cannot fit; `min_covar` is passed; convergence is recorded; with the column present the result is unchanged. |

## PART 3 — Ripple analysis (iterated)

**Pass 1 — who consumes `regime_hmm`.** `[V]` `regime_label`, `survival_timeline`,
`hierarchy_weights`, and the band-width path. So a disabled HMM changes regime labels, which
changes survival classification — a **published-number** consequence, not cosmetic.

**Pass 2 — does the returns-only fallback change results when the column IS present?**
`[V]` No: the fallback triggers only when the volatility feature is unusable. With the column
present, `X_clean` is non-empty and the code path is identical. Asserted.

**Pass 3 — the `min_covar` change.** `[V]` Removing the jitter changes the fitted model
slightly even in the normal path, because the jitter is currently applied unconditionally
(`X_clean + N(0, 1e-6)`). That is a **behaviour change** and must be stated, not slipped in.
`min_covar=1e-6` is the donor's documented mechanism for the same problem. Before/after on the
planted swing must show the same regime count; if it does not, that is a finding.

**Pass 4 — `monitor_.converged` availability.** `[V]` `hmmlearn` 0.3.3 exposes `monitor_`;
guarded with `getattr` so a version without it does not raise.

**Pass 5 — anything new?** `[V]` `fit_gmm` already degrades to returns-only, so it is the
in-repo precedent for this fix — the HMM is the outlier that refuses. That is evidence the
intended behaviour is to degrade, recorded.

## PART 4 — Verification
```bash
.venv/bin/python -m pytest tests/test_regime_detector.py -q
.venv/bin/python -m pytest tests/test_model_triage.py -q
ruff check . && ruff format --check .
```
Acceptance:
1. Without `volatility_21d`, the HMM fits, produces ≥2 distinct regimes on a planted 10× vol
   swing, and reports **no** error (measured before: 0 regimes, "insufficient observations").
2. With `volatility_21d` present, the regime output is **unchanged** from before the fix.
3. A genuine shortage (too few rows *with* a usable feature) still refuses, and the message
   names the real cause.
4. `min_covar` is passed to `GaussianHMM`; no observation jitter remains.
5. Convergence is recorded and a non-converged fit is visible on the result.

## PART 5 — Not doing
- Not replacing `hmmlearn`/`ruptures`: both are the named donors, installed, and the
  measurement shows they work. The defect is our feature plumbing.
- Not touching `fit_gmm` (already degrades — it is the precedent, not the problem).
- Not adding a `slow` marker or a skip: per standing rule 9, the test asserts.