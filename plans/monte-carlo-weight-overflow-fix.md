# Monte Carlo importance-weight overflow — the focused fix plan

*2026-12-10. Target: `operator1/models/monte_carlo.py`. Supersedes PART 1 of
`plans/monte-carlo-industry-methods-adoption-plan.md` with the exact edit.*

## The defect, restated in one line

`run_monte_carlo` converts per-path log importance weights to linear weights with
a bare `exp`, so a log-weight above ~709 (float64's `exp` limit) becomes `inf`,
the normaliser divides `inf/inf`, and the published survival probability for that
horizon becomes **`nan`**.

```python
# operator1/models/monte_carlo.py:1061-1062
# Importance weight = exp(log_weight).
all_weights.append(float(np.exp(lw_is[i])))
```

The normalisation that then fails:

```python
# :1066-1068
w_sum = weight_arr.sum()
weight_arr = weight_arr / w_sum if w_sum > 0 else np.ones(len(weight_arr)) / len(weight_arr)
```

## Why it happens (measured, not reasoned)

The tilt contributes `1.5u + 1.125` per step where `u = (z - mean)/std`, so a
plain tilt is *safe and self-correcting*: with ordinary regime stds the summed
log-weight is strongly negative (−217 to −283 over 252 steps).

The overflow needs the **jump** term against a **floored** regime std:

| Configuration, 252 steps, tilt 1.5 | max log-weight | `exp` |
|---|---|---|
| tilt only, ordinary stds | −217 | finite |
| tilt only, crisis regime at the `1e-6` floor | −283 | finite |
| **+ jump (`jump_std=0.01`) vs floored std** | **+5285** | **overflow → `inf` → `nan`** |

A jump of `0.01` over `std = 1e-6` gives `u = 10_000`, so a single jumped step
contributes ~15_000 to the log-weight.

Reproduced through the real entry point, not the sampler in isolation:

```
run_monte_carlo(cache_with_spikes, burnout_distributions={regime: std=1e-6, n_obs=50})
  -> survival_probability = {'1d': 0.9999…, '5d': 0.9999…, '21d': nan, '252d': nan}
  -> RuntimeWarning: overflow encountered in exp
  -> effective_sample_size = 0.0
```

Both conditions occur together in production: `stage5_forward.py:212` passes
`burnout_distributions` whenever the burn-out model calibrated, and
`run_monte_carlo` auto-calibrates jumps from `jump_spike_flag`. Note the short
horizons stay finite — the failure is horizon-dependent, so it hides.

## The two implicated sites

| Line | Code | Role |
|---|---|---|
| 1062 | `np.exp(lw_is[i])` | the overflow |
| 436 | `dist.std = 1e-6` | floor when a regime's realised std is ~0 |
| 1555 | `std=max(_bo_std, 1e-6)` | floor for burn-out-injected regimes |
| 1072 | `ess = 1/(Σw²)` | computed, never consumed (see below) |

---

## The fix

### Change 1 — stabilise the exponentiation (required, exact)

Subtract the batch maximum before exponentiating, in **log space**, before any
`exp` happens. The subsequent normalisation divides by the sum, so the result is
mathematically identical.

```python
# Replace the per-path exp with a batch computation, then log-sum-exp.
lw = np.asarray(lw_is, dtype=float)
if lw.size:
    lw = lw - lw.max()          # <= 0 everywhere, so exp cannot overflow
all_weights.extend(np.exp(lw).tolist())
```

**Why this is exact, not approximate.** For any constant `m`,
`exp(lw_i − m) / Σ exp(lw_j − m) == exp(lw_i) / Σ exp(lw_j)`: `m` cancels. The
only difference is that the numerator can no longer reach `inf`.

Measured:

```
safe batch  [-3.0, -1.5, -0.7, -2.2]
  direct      [0.05655657 0.25346895 0.56410552 0.12586896]
  stabilised  [0.05655657 0.25346895 0.56410552 0.12586896]
  max abs diff = 1.11e-16   (machine epsilon)

failing batch [-283.0, -217.5, -900.0, 5285.47]
  direct      [0. 0. 0. nan]        <- inf/inf
  stabilised  [0. 0. 0. 1.]         <- finite and correct
```

The stabilised result on the failing batch is *correct*: one path with a
log-weight 5500 above the rest genuinely carries all the weight, which is exactly
what the effective-sample-size warning below is for.

### Change 2 — a return-scale floor for `RegimeDistribution.std` (required)

`1e-6` is four orders of magnitude below any plausible **daily return** std. A
regime whose realised std is that small is not a low-volatility regime, it is a
degenerate fit. Derive the floor from the data rather than a magic constant: a
small fraction of the cross-regime return std, clamped to a sane minimum.

This is a **modelling change** and is treated as one: it alters numbers, so it
gets its own before/after measurement (below), not a silent edit.

### Change 3 — consume the effective sample size (the missing alarm)

`run_simulation` computes `ess = 1/(Σw²)`; `MonteCarloResult.effective_sample_size`
is populated; **nothing reads it** (verified by grep across `operator1/`). ESS is
precisely the diagnostic that makes Change 2's degenerate regime visible: it
answers "is this one path drowning out the other 9,999?".

Add a warning when `ess / n_paths` falls below a threshold, and keep the value on
the result. This is additive.

---

## What this changes about published numbers

Stated plainly, because the earlier revert was right to insist on it:

| Regime | Before | After |
|---|---|---|
| Ordinary data (no jumps, normal stds) | finite, correct | **identical to machine epsilon** |
| Jump + floored std | **`nan`** | finite probability |
| Degenerate regime (Change 2) | flat-`nan` regime contributes noise | floor changes its std → numbers move |

So two of the three rows either do not move or replace `nan` with a number. Only
Change 2 moves a previously-finite value, and only for degenerate regimes.

## Verification plan

1. **Equality on safe data.** Over ~12 seeds on a fixture *without* spikes, the
   survival probabilities before and after are equal to machine epsilon. This
   proves the stabilisation is a no-op when nothing overflows. Negative control:
   the same fixture *with* spikes and a floored burnout regime goes `nan` → finite.
2. **Positive control for Change 2.** A synthetic regime with `std=1e-6` is
   floored; assert the resulting std is above the floor and the survival
   probability is finite.
3. **ESS alarm.** The pre-fix degenerate batch raises the warning; a healthy
   weight vector does not.
4. **Horizon coverage.** The repro must be checked at `21d` and `252d` (the two
   that go `nan`), not only where it already passes.

## Explicitly out of scope

- **Vectorising the sampler.** Real (373× measured) and the earlier revert was
  right that doing it *before* this fix turns a lucky `0.0` into a `nan`. It is
  Phase 4 of the adoption plan and must land **after** this.
- **The bootstrap-vs-error-bar question.** `sqrt(variance/N)` is a separate
  addition (Phase 2 there); this plan only removes the `nan`.
- **Any change to the tilt, the jump model, or the survival thresholds.**

---

## Phase 1b/1c — implemented, with measurements (2026-12-10)

### 1b — the derived return-scale floor: DONE

Added `floor_regime_std(std, reference_std)` and wired it into both sites
(`estimate_regime_distributions` and the burn-out override). The floor is
`max(1% of the cross-regime return std, 1e-5)`.

Why those numbers, measured rather than chosen:

| Quantity | Value |
|---|---|
| Cross-regime daily-return std (fixture) | **0.02146** |
| Derived floor (1% of it) | **0.000215** |
| Old magic floor | 1e-6 |
| How far the old floor was below plausible | **215x** |

Behaviour check:

```
floor(1e-6, ref=0.0215) = 0.000215   (was 1e-6)
floor(0.03, ref=0.0215) = 0.030000   (above the floor: unchanged)
floor(1e-6, ref=None)   = 0.000010   (absolute backstop)
```

Published numbers, before → after:

| Fixture | Before | After |
|---|---|---|
| Degenerate burn-out regime + spikes, 252d | `nan` | **1.0** |
| Ordinary data, no override | unchanged | **unchanged** |

### 1c — bounding the jump term: measured, then deliberately NOT done

The plan listed jump-bounding as a required third change. Measurement says it is
the wrong fix, and here is the number that decides it:

| Configuration | Worst log-weight | `exp` |
|---|---|---|
| **With the derived floor** (reference available) | **−170.1** | finite, never overflows |
| Absolute-backstop floor only (reference unavailable) | +2856 | overflows — but log-sum-exp returns a **finite, correct** value |
| Before any fix (old 1e-6 floor) | **+17,649** | `inf` → `nan` |

So: with the floor in place the weight never overflows on a dataset where a
reference std exists. Where it can still overflow, the stabilisation already
makes the result finite *and correct* — one path genuinely dominates, which is
what the effective-sample-size warning exists to report.

Bounding the jump would clip the `jump_std/std` ratio at an arbitrary multiple,
silently removing the extreme path that carries the tail information this
simulation exists to capture. That is a modelling change with no demonstrated
defect behind it, and it would move published answers for every path with a jump.

**Decision: not implemented.** The control for a dominating path is the ESS
warning (Phase 3), not a clipped input. Recorded here so it is not re-proposed as
an oversight.

---

## Phase 2 and Phase 3 — implemented (2026-12-10)

### Phase 2 — a real error bar: DONE

`MonteCarloResult.simulation_standard_error` holds `sqrt(p(1-p)/N)` computed on
the weighted path outcomes (QuantLib's `errorEstimate()`). It is a separate field
from `survival_stats`, which is the bootstrap; both are kept because they answer
different questions.

Positive control, measured on an intermediate-survival fixture at N=200:

| horizon | p | measured SE | `sqrt(p(1-p)/N)` | match |
|---|---|---|---|---|
| 1p | 1.00000 | 0.00000000 | 0.00000000 | yes |
| short | 0.78329 | 0.02913293 | 0.02913293 | **exact** |
| mid | 0.58781 | 0.03480587 | 0.03480587 | **exact** |
| long | 0.46808 | 0.03528324 | 0.03528324 | **exact** |

And it shrinks with N as an error bar must (checked separately in the tests).

### Phase 3 — the ESS alarm: DONE

`run_monte_carlo` now sets `effective_sample_size_ratio` and
`weight_degeneracy_flag`, and logs a warning naming the effective path count when
the ratio falls below `_ESS_DEGENERACY_THRESHOLD = 0.1`.

### A pre-existing defect found and fixed while doing this

**`n_bootstrap` changed the published survival probabilities.** The bootstrap
consumed draws from the same `rng` the simulation uses, so asking for more
confidence resamples shifted the RNG position for every later horizon. Measured
on identical inputs:

```
n_bootstrap=5   -> {'mid': 0.03470156625022797}
n_bootstrap=50  -> {'mid': 0.03483565877141581}
```

A diagnostic parameter must not move the number it describes. Fixed by giving the
bootstrap its own stream seeded from `random_state`. This is a real correctness
fix, independent of the overflow work, and it was found only because a test
asserted that SE is invariant to `n_bootstrap`.

Two boundary facts recorded so they are not re-learned:

- At `p = 1.0` the measured SE is float residue (~7.9e-18), not
  `sqrt(p(1-p)/N)`. The closed form, fed the rounded `p`, invents ~7.5e-10 of
  variance that does not exist. The measured value is the correct one.
- `[1.0, 1e-12, ...]` is a *healthy* weight vector after normalisation. A
  degenerate fixture needs one huge weight among many ordinary ones.

---

## Phase 4 — the sampler is vectorised (2026-12-10)

Replaced the Python double loop over `n_paths x n_steps` with array work. The
regime path still walks sequentially in `t` (a Markov chain has to), but it now
advances all paths together, so the loop is `n_steps` iterations instead of
`n_paths x n_steps`.

### Gate G-VEC — distribution equivalence (PASS)

Measured against the serial oracle captured *before* the change, 12 seeds each:

| config | vec mean | oracle mean | diff | noise band | vec std | oracle std | pass |
|---|---|---|---|---|---|---|---|
| plain | 0.000170 | 0.000183 | 1.31e-05 | 5.00e-05 | 0.014807 | 0.014786 | yes |
| tilted | −0.021134 | −0.021111 | 2.28e-05 | 6.68e-05 | 0.016215 | 0.016188 | yes |
| jumps | 0.000170 | 0.000193 | 2.24e-05 | 7.87e-05 | 0.014808 | 0.014824 | yes |

Every difference is inside the seed-to-seed noise band of the serial reference
itself, which is the standard the earlier revert demanded (a single-fixture match
is not sufficient).

### Gate G-SPEED (PASS)

```
10,000 paths x 252 steps: 0.415s   (serial measured at ~103s -> 248x)
```

The whole MC test suite also went from ~600s to 91s.

### A bug in my own vectorisation, caught before it shipped

The first draft computed the jump magnitude as
`jump_mean*n_jumps + N(jump_mean, jump_std, size=n_jumps)`, which double-counts
the mean. It passed the equivalence check only because `jump_mean` defaults to
`0.0`. Measured directly:

```
serial   mean=0.35002 sd=0.02640   (theory 0.35000, 0.02646)
my buggy mean=0.48229 sd=0.02649
correct  mean=0.35000 sd=0.02649
```

The correct form is `jump_mean*n_jumps + jump_std*sqrt(n_jumps)*Z` with a
*standard* normal `Z`. Fixed, and the reason is recorded in the code comment.
This is the second time in this work that a default of `0.0` hid a mean-handling
error -- worth remembering.

---

## Phase 5 — adaptive sample count (2026-12-10)

`n_paths` is no longer only a guess. `run_monte_carlo_adaptive` samples until the
simulation's own error bar (Phase 2) is below a stated target, within bounds.

Opt-in by construction: `run_monte_carlo` keeps its fixed default and gained no
tolerance parameter, which is pinned by a test.

The three-branch gate, measured:

| Branch | Target SE | Paths used | Achieved SE | Converged |
|---|---|---|---|---|
| Loose | 0.05 | **100** | 0.0500 | yes |
| Tight | 0.01 | **3,200** | 0.0088 | yes |
| Impossible | 1e-6 | 400 (max) | 0.0249 | **no** |

Batch histories show the growth rather than only the endpoint:
`[100]` for loose, `[100, 200, 400, 800, 1600, 3200]` for tight.

The branch that matters is the third: reaching `max_paths` without meeting the
target returns `converged=False` and logs why. A run that cannot deliver a
precision must not report that it did.

A-priori sizing is exact rather than heuristic: `p(1-p) <= 1/4` for any
proportion, so `N >= 1/(4*se^2)` guarantees the target without knowing the
answer -- `adaptive_n_paths_for_error(0.01) == 2500`.

---

## Phase 6 — the variance-reduction study, and a real bug it exposed (2026-12-10)

### The study found a defect, not just a number

Antithetic sampling in this pipeline was **biased**. The mirror was built as
`-return_paths`, which negates the *drift* along with the random shock, so every
mirrored pair averaged to **zero instead of to the drift**. Measured on the
terminal cumulative-return estimator:

| | mean terminal factor | vs truth |
|---|---|---|
| plain | 1.017243 | — |
| antithetic (before) | **1.007216** | **0.98% low** |
| truth (400k plain paths) | 1.017063 | — |

400,000 paths did not shrink the gap — the signature of bias, not noise. The
mechanism is exact: a pair `(mean + shock)` and `-(mean + shock)` has mean 0,
while `(mean + shock)` and `(mean - shock)` has mean `mean`.

Fixed by mirroring the shock only: `mirror = 2*mean - path`. After the fix the
two agree to 0.000281 (was 0.0100), i.e. within Monte Carlo noise.

### The measured variance reduction, with the bias removed

| technique | variance | mean | rel. bias | variance reduction |
|---|---|---|---|---|
| plain MC | 7.993e-06 | 1.017340 | — | — |
| antithetic | 1.291e-07 | 1.017333 | **0.001%** | **98.4%** |

So the technique delivers what it was adopted for — but it had been buying that
reduction with accuracy. It now does both.

### A measurement mistake worth recording

The first version of this study used *mean path return* as the estimator. That is
symmetric under mirroring, so the paired mean is exactly constant and the
measured variance collapsed to 0 for both techniques — reporting a 100%
"reduction" that was an artifact of the estimator. The estimator has to be
nonlinear; the survival check consumes a nonlinear one, so that is what the
study now uses. A symmetric estimator cannot measure an antithetic effect.

### Sobol / quasi-MC: not adopted yet

`scipy.stats.qmc.Sobol` is available (scipy 1.15.3, no new dependency), and both
Google's tf-quant-finance and pfhedge ship it. It is **not** wired in here
because a fair comparison needs the QMC draws fed through the whole sampler
(regime switching plus jumps), not substituted for one component; a partial
substitution measures nothing. Recorded as the next step rather than claimed as
done.

---

## The full suite was run to completion (2026-12-10)

This closes the verification gap that was open through the earlier cache-handler
work. First complete single-pass run of the entire suite:

```
tests=1989  failures=0  errors=0  skipped=90
```

The 90 skips are the optional-dependency and network gates (plotly, niceboard,
live endpoints), not suppressed failures.

This run also covers every phase of this plan: the overflow fix, the regime std
floor, the simulation standard error, the ESS alarm, the vectorised sampler, the
adaptive path count, and the antithetic bias fix -- all in one pass, no failures.

Worth noting the wall time: earlier attempts did not finish because the serial
sampler made the Monte Carlo suites dominate the run. After phase 4 the same
suites run roughly 6x faster, which is why this pass completed.

---

## Final verification after the tf-quant work (2026-12-10)

```
FINAL FULL SUITE: tests=2015  failures=0  errors=0  skipped=90
```

Up from 1,989 at the previous full pass -- the delta is the tests added since
(tf-quant structure, and the phase-6/5 sets landing in one file). Still zero
failures.

Lint state on every file this work touched:

- `ruff check` -- clean repo-wide.
- `ruff format --check` -- clean on all 9 files I wrote or edited.

That last point is a correction worth recording. Two commits earlier in this
work were made while a lint error was present (`a8a7e17` shipped with I001 in a
test file, and `monte_carlo.py` had drifted from `ruff format` because I checked
`ruff check` but not `ruff format`). Both are fixed now, and the rule I follow
from here is: **both `ruff check` and `ruff format --check` after every edit, not
just before a commit.**

The repo-wide `ruff format` baseline shows 121 files that would be reformatted.
114 of those are pre-existing drift from a formatter-version difference (they are
non-conforming at the branch base too, untouched by this work); the other 7 were
my new files and are now formatted. I have deliberately not reformatted the
pre-existing 114 -- that would be a 100-file unrelated diff in a Monte Carlo
branch.
