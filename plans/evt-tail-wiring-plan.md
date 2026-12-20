# EVT tail calibration: the GPD is fitted and discarded (R17)

**Status: PARTIALLY IMPLEMENTED — DECISION TAKEN. Read this line, not the PART 3–5 headings.**
**Trigger:** repo-wide review finding R17 (`plans/repo-wide-review-ledger.md`), closed as R32.
**Standing rules 6–8 applied:** research at the donor (PART 0), an explicit donor-vs-ours
comparison (PART 0.6), a listing (PART 3) and a plan were done *before* code moved.

**What was decided, and what is current:**

| question | answer |
|---|---|
| Was the GPD wired into the simulated tail? | **NO — rejected on ground truth.** The plan's own draws proposal measured WORSE than the existing sampling (PART 0.9), so it was superseded before any code changed. |
| Is anything implemented? | **YES — the analytic diagnostic** (PART 2b): `RegimeDistribution.tail_probability(x)`, `evt_exceedance_rate`, `MonteCarloResult.tail_probability`, `_regime_is_bounded`. It does not touch the simulated `survival_probability`, so no published figure moves. |
| Do PART 3–5 still describe pending work? | **NO.** They describe the *rejected* draws approach and are retained as the record of what was considered. Nothing in them should be executed. |

An earlier revision of this header said "**No code has changed for this finding**" while PART 2b
said IMPLEMENTED — the two could not both be current, and a reader following the header would
have re-planned work that was already done and rejected. Corrected here (same defect class as
R35, a plan that contradicts itself).

## PART 0 — Research (donor read at source)

The code already names its donor, so the donor is not in question; the *method* is:

> `# E1: EVT tail calibration via GPD (Peaks-Over-Threshold).`
> `# McNeil & Frey (2000), standard in bank risk management.`
> — `operator1/models/monte_carlo.py:552-555`

The implementation donor is SciPy's `scipy.stats.genpareto` (read at source,
`docs.scipy.org/doc/scipy/reference/generated/scipy.stats.genpareto.html`):

* `genpareto` is the **Generalized Pareto** distribution, `f(x, c) = (1 + c·x)^(-1 - 1/c)`,
  support `x >= 0` for `c >= 0`, `0 <= x <= -1/c` for `c < 0`.
* `c` is the **shape**; `loc` and `scale` shift and scale it
  (`pdf(x, c, loc, scale) == pdf((x-loc)/scale, c) / scale`).
* `genpareto.fit(data)` estimates `(c, loc, scale)`; `genpareto.rvs(c, loc, scale, size=...)`
  draws variates; `genpareto.ppf(q, c, loc, scale)` inverts.

The POT method's shape (McNeil & Frey 2000, as cited by the existing comment):

1. choose a high threshold `u` (the code uses the **P5 percentile**, i.e. the lower tail);
2. exceedances are `u - r` for returns `r < u` — **positive** residuals, which is what a
   `genpareto` with `loc=0` and support `x >= 0` expects;
3. fit `(ξ, β)` = `(c, scale)` to the exceedances;
4. the tail quantile follows
   `VaR_p = u - (β/ξ)·((n/N_u·(1-p))^(-ξ) - 1)` for `ξ != 0`, and the
   `ξ → 0` limit `u - β·ln(n/N_u·(1-p))`.

**Key check against our own code:** our fit already does exactly steps 1–3 correctly —
`_lower_threshold = percentile(regime_returns, 5)`, `_exceedances = _lower_threshold -
returns[returns < _lower_threshold]` (positive residuals), `genpareto.fit(_exceedances, floc=0)`.
So the **estimation half is right**; only the use of the estimate is missing.

## PART 0.5 — COMPARISON: donor mechanism vs ours, at `2af5481`

| step | the donor does | ours does | difference | classification |
|---|---|---|---|---|
| threshold | high quantile of the loss tail | P5 of `regime_returns` | same idea, lower tail | **equivalent** |
| exceedances | `u - r` for `r < u` (positive) | `_lower_threshold - returns[returns < _lower_threshold]` | identical | **equivalent** |
| fit | `(ξ, β)` via GPD MLE | `genpareto.fit(_exceedances, floc=0)` → `_xi`, `_scale` | identical | **equivalent** |
| **draw tail** | sample exceedances from the fitted GPD and map back through `u` | **nothing** — the fit is stored in `dist.evt_*` and read by no one | **wiring absent** | **defect (F08)** |
| sampling today | — | `t_dist.rvs(df_t, loc=mean, scale=std)` for the whole distribution (line 1617) | the tail is whatever Student-t gives, not the fitted tail | **the gap** |

Measured deadness of the fit (repo-wide): `evt_fitted`, `evt_xi`, `evt_scale`,
`evt_threshold` = **4 declarations + 4 writes + 0 reads**
(`grep -rn 'evt_fitted\|evt_xi\|evt_scale\|evt_threshold' --include=*.py .`).

## PART 0.9 — GROUND TRUTH: the plan's own approach was WRONG (measured)

Plan step 4 ("measure ours — a fixture where a correct implementation and a wrong one give
different answers") was executed **before** implementing, and it refuted PART 2:

| sampler | P(r<−0.05) | P(r<−0.07) | mean abs quantile error |
|---|---|---|---|
| A student-t (current production) | 0.00787 | 0.00199 | 0.007390 |
| B *replace* sub-threshold draws with GPD draws | 0.00971 | 0.00228 | **0.009601 — worse** |
| C draw count *and* size from the GPD | 0.01296 | 0.00311 | **0.015049 — worse still** |
| EMPIRICAL truth | 0.00476 | 0.00119 | 0 |

**Replacing sampled tails makes the tail estimates worse**, because the *count* of tail draws
still comes from the too-heavy body distribution. The comment's stated purpose — "more accurate
**crisis probability estimation**" — is not served by draws at all. McNeil-Frey's actual use of
the fit is **analytic**:

```
P(r < x) = p_exc * (1 + xi*(thr - x)/scale)^(-1/xi)      for x < thr
```

and that is what fixes the 70% overstatement:

| x | empirical | student-t (current) | GPD analytic |
|---|---|---|---|
| −0.040 | 0.01310 | 0.01882 (**+44%**) | 0.01244 |
| −0.050 | 0.00476 | 0.00823 (**+73%**) | 0.00566 |
| −0.060 | 0.00238 | 0.00392 (**+65%**) | 0.00266 |
| −0.070 | 0.00119 | 0.00201 (**+69%**) | 0.00128 |

So the wiring target changes: **expose the fitted GPD as a tail-probability function**, not as a
draw substitute. That is a smaller change, it uses the value that is already computed, and it
does not touch the sampling loop at all — `compute_anticipated_survival` is left alone.

## PART 1 — What the defect costs

`genpareto.fit()` runs **once per regime** on every Monte-Carlo call: an MLE on the tail
exceedances, inside a `try`, per regime. The result is stored and dropped. So the pipeline pays
the cost of a tail-calibrated model and gets Student-t tails — the comment's stated purpose
("for more accurate crisis probability estimation") is not delivered.

Severity: **high but contained.** The Student-t fallback is not wrong, it is *generic*: it
fits two moments to the whole sample and cannot represent the tail separately. The EVT path
was added to do exactly that and is inert.

## PART 2 — The change (not yet made)

Wire the fitted tail into the sampling path at `monte_carlo.py:1614-1619`:

```python
dist = dist_list[regime_idx]
if dist.use_student_t and dist.df_t > 2:
    ...
    r = float(t_dist.rvs(...))
else:
    r = float(rng.normal(dist.mean, dist.std))
```

becomes (sketch): when `dist.evt_fitted` **and** the drawn `r` falls below
`dist.evt_threshold`, **re-draw the tail from the fitted GPD** — i.e. replace the exceedance
magnitude with `evt_threshold - genpareto.rvs(dist.evt_xi, loc=0, scale=dist.evt_scale)`.

This is deliberately the **minimal** wiring: it changes only the lower tail, only for regimes
where the GPD fitted, and leaves the body of the distribution on the existing path.

## PART 2b — IMPLEMENTED (2026-12-15): the diagnostic, not the drawers

Shipped as an **analytic diagnostic**, so the simulated `survival_probability` is untouched
(byte-identical) and a published figure cannot move:

| change | file |
|---|---|
| `RegimeDistribution.tail_probability(x)` — McNeil-Frey POT form, three distinguishable answers: a number, `0.0` (bounded support), `None` (not fitted / at-or-above threshold) | `operator1/models/monte_carlo.py` |
| `evt_exceedance_rate` recorded at the fit site (exact by construction — the threshold IS the P5) | same |
| `MonteCarloResult.tail_probability: dict[regime, P]` at a −5% reference level | same |
| `_regime_is_bounded(result, regime)` — names ξ<0 so a `0.0` reads as "bounded", not "missing" | same |

**Measured on the real 502×354 daily cache:** both fitted regimes have ξ<0
(`low_return` −0.78, `moderate_return` −1.21), so their P(r<−5%) is **legitimately 0** — the
support boundary (`thr + scale/xi`) is only −1.56% and +0.57% respectively. The fit says a 5%
daily loss is impossible in those regimes, and the diagnostic now says so explicitly rather
than leaving a bare zero.

**Two errors of mine caught here, both by measurement rather than review:**
1. The support boundary is ``thr + scale/xi``, **not** ``thr - scale/xi``. I had the sign
   wrong in the code comment, in the plan, *and* in the first two versions of the test; the
   wrong form put the boundary on the wrong side of the threshold and made a valid fixture look
   invalid.
2. `x >= threshold` returns `None` **before** the support check, so a point above the threshold
   is never a zero regardless of where the support ends. My first test asserted `0.0` at such a
   point and failed.

## PART 3 — Listing: the REJECTED draws approach (kept as record; do not execute)

| file | change |
|---|---|
| `operator1/models/monte_carlo.py` | in the regime sampling loop (~1614), after drawing `r`: if `dist.evt_fitted and r < dist.evt_threshold`, replace `r` with a GPD-tail draw. Add a module-level `_EVT_ENABLED` flag reading config (see PART 4.3) |
| `operator1/models/monte_carlo.py` | add the docstring note that the tail now comes from the fitted GPD, and remove the "WRITE-ONLY" annotation added by R17 |
| `tests/test_monte_carlo_evt_tail.py` (new) | property tests: (a) with `evt_fitted=False` byte-identical to today; (b) with a fitted GPD and a large sample, the empirical tail below the threshold matches `genpareto` within tolerance; (c) tail draws never exceed the GPD support `-1/ξ` (finite for `ξ<0`) |
| `config/global_config.yml` | optional `monte_carlo.evt_tail` bool (default **false**) so the change is opt-in until validated on a real run |

## PART 4 — Ripple analysis (iterated)

1. **Does this change the API?** No — internal to the sampling loop; `run_monte_carlo`'s
   signature and result shape are unchanged.
2. **Does it move the default output?** **YES if enabled.** Every Monte-Carlo path that dips
   below the P5 threshold is affected, which moves survival probability, VaR/ES and the
   confidence bands. That is why it is a model change and why the flag defaults to off.
3. **Should it be opt-in or on?** Opt-in (`monte_carlo.evt_tail: false`), matching how F09's
   `survival_triage` and F15's `lstm_enabled` were handled in this repo: default no-op, so no
   published number moves until someone validates it on real data.
4. **Is the fit good enough to trust?** Evidence: `len(regime_returns) >= 50` and
   `len(_exceedances) >= 5` are required before fitting, and the fit is inside `try` with a
   debug log on failure. With 5 exceedances a GPD fit is **weak** (the tail has ~5 points).
   A `>= 20` exceedance floor should be considered part of the change, not an afterthought.
5. **Does `floc=0` hold?** Yes and it must: exceedances are positive by construction, and
   `floc=0` fixes the location so the fitted support is `[0, -1/ξ)` — the correct tail form.
   The existing fit is right.
6. **Sign convention.** Our exceedances are **losses** (positive = how far below the P5
   threshold). So the tail draw must be *subtracted*: `r = threshold - gpd_draw`. Getting this
   backwards would invert the tail — a sign error here would be invisible in aggregate stats
   and is the single most likely mistake, so it needs its own test (PART 3(b)).
7. **Does this interact with the other two F08 discards?** No: `_marchenko_pastur_clean`
   (six-proxy denoising) and `get_catalyst_tier_weights` (tier sizing) are separate seams.
   Each needs its own plan; this document covers only the EVT tail.
8. ~~**Does it change the antithetic / QMC paths?** ... breaks the antithetic pairing in the
   tail only.~~ **RETRACTED — the premise was wrong, verified by AST.** The sampling loop that
   draws the per-regime return (L1613-1619) is inside `compute_anticipated_survival`
   (L1535-1652), which has **no antithetic pairing at all** (grep: zero mentions). Antithetic
   mirroring lives in a different function, `simulate_return_paths` (L1077-1089, gated by
   `use_antithetic` at L901), which does not fit a GPD and does not call this loop. So there is
   no interaction to resolve and no pairing to preserve. Recorded because I asserted the
   interaction before checking, which is the same pattern as every false positive in this
   engagement.

Iteration 2 surfaced items 4, 6 and 8; iteration 3 surfaced nothing new.

## PART 5 — Verification that WOULD have applied to the rejected approach (not pending work)

1. Flag off → **byte-identical** to current output on a fixed seed (the gate this repo uses).
2. Flag on, fixed seed → the empirical exceedance distribution matches `genpareto(ξ, 0, β)`
   by a two-sample test or an explicit quantile comparison.
3. Sign test: with a strongly negative `ξ` (bounded tail) no draw exceeds the support bound.
4. Exceedance floor: assert the fit only runs with `>= 20` exceedances once that is added.
5. `ruff check` + `ruff format --check`; full suite on CI, not locally.

## PART 6 — Not doing, and why

* **Not enabling it by default.** It moves survival probabilities and confidence bands. Rules
  6–8 exist for exactly this; a silent change to published numbers is worse than an inert fit.
* **Not deleting the fit.** The estimation half is correct and cheap relative to the
  simulation; deleting it would remove the ability to make this change later.
* **Not bundling the other two F08 discards here.** One model change per plan, so each can be
  validated and reverted independently.
