# Monte Carlo industry-methods adoption — adaptive convergence, robust weights, quasi-MC

*Research date: 2026-12-09. Target: `operator1/models/monte_carlo.py` (2064 lines).*

## Why this plan exists

The Qlib comparison is **closed and negative for this topic**: Microsoft's Qlib is
a supervised-learning backtesting framework with **zero** Monte Carlo. Verified by
code search — `monte` in `microsoft/qlib` returns **0** hits; its "simulation" and
"bootstrap" matches are rolling-retrain and sampling utilities, not stochastic path
simulation. Nothing in Qlib can manage our models' MC layer, because Qlib has no MC
layer. The Qlib adoption work stays as it is; this is a separate research thread
into projects where **Monte Carlo is a primary model**.

Three such projects were read at source level. Two are built by companies and used
in production:

| Project | Who | Why it qualifies |
|---|---|---|
| **QuantLib** | Industry standard; the MC engine banks use | MC is the pricing core: `McSimulation`, `MonteCarloModel`, path pricers |
| **google/tf-quant-finance** | Google | MC is one of three first-class valuation methods |
| **pfnet-research/pfhedge** | Preferred Networks (company) | Deep hedging — MC path generation is the primary model |

## The scope decision (read this before objecting to anything below)

An earlier attempt to touch this file was **reverted deliberately** and the reason
recorded: vectorising the sampler changed published probability numbers, and the
change was called a performance fix when it was really a modelling change. That
reasoning was correct and this plan respects it.

**This plan keeps that two-change rule and gives each change its own phase and gate.**
The difference from the earlier attempt is that both changes are now *specified from
industry source* rather than invented, and the vectorisation is proven
distribution-equivalent before it is allowed to replace anything.

Three facts measured during research make this cheap enough to be worth doing:

- Serial sampler costs **103 s per horizon** at `n_paths=10_000` (measured; the
  earlier record said 246 s — same order, confirmed).
- A vectorised core costs **0.276 s** for the same work — **373x** (measured).
- The vectorised core is **distribution-equivalent**: mean-of-means differs by
  `1.31e-05` and sd differs by `2.08e-05`, both below the `4.6e-05` seed-to-seed
  noise of the serial reference itself.

---

## Defects found while researching (each reproduced)

### D1 — The parameter that makes MC survive is the parameter that breaks the weights

This is the **root cause of the earlier revert's `nan`**, now reproduced minimally.
The earlier record attributed the overflow to the importance tilt alone. That is
**not the mechanism** — I tested it:

| Configuration, `n_steps=252`, `importance_tilt=1.5` | max log-weight | `exp()` |
|---|---|---|
| tilt only, ordinary regime stds | **−217** | finite |
| tilt only, crisis regime with `std` at the `1e-6` burn-out floor | **−283** | finite |
| **+ jump component** (`jump_std=0.01`) vs floored regime | **+5285** | **overflow → `inf` → `nan`** |

So the tilt contributes `1.5u + 1.125` per step, where `u = (z − mean)/std`; that
is O(1) and *negative on average*, which is why the plain-tilt cases are safe. The
overflow happens when the **jump term inflates `z` while `std` sits at the floor**:
a jump of size `0.01` against `std = 1e-6` gives `u = 10_000`, so one jumped step
can contribute ~15_000 to the log-weight and 252 steps reach `log w > 709`
(the float64 `exp` limit).

The two implicated sites:

- `operator1/models/monte_carlo.py:1555` — `std=max(_bo_std, 1e-6)` when injecting
  burn-out regimes.
- `operator1/models/monte_carlo.py:436` — `dist.std = 1e-6` when a regime's realised
  std is ~0.

Both floors exist for a good reason (division by zero) but `1e-6` is four orders of
magnitude below any plausible **daily return** std, and the jump term is not scaled
to it. Consequence: `all_weights.append(float(np.exp(lw_is[i])))` at line **1062**
returns `inf`, `w_sum` becomes `inf`, normalised weights become `nan`, and the
published survival probability is `nan`.

**This is confirmed live, end-to-end, not merely latent-behind-a-revert.** Both
conditions occur together in the production path: `stage5_forward.py:212` passes
`burnout_distributions` when the burn-out model calibrated, and `run_monte_carlo`
auto-calibrates jumps whenever `jump_spike_flag` is present with any spike. So a
company that has both a detected jump history **and** a burn-out regime whose
realised std is ~0 produces `nan`. Reproduced through the real entry point:

```
run_monte_carlo(cache_with_spikes, burnout_distributions={regime: std=1e-6, n_obs=50})
  -> survival_probability = {'1d': 0.9999…, '5d': 0.9999…, '21d': nan, '252d': nan}
  -> RuntimeWarning: overflow encountered in exp
  -> effective_sample_size = 0.0
```

Note that `1d`/`5d` are **finite** and `21d`/`252d` are `nan` — shorter horizons
accumulate fewer jumped steps, so the failure is horizon-dependent. A user reading
only the short horizons would not notice that the number they care about (the
252-day survival probability) is missing. That is the worst shape a bug can take.

### D2 — The reported uncertainty is not an error bar

`bootstrap_survival_probability` resamples **the same finite path set** 1000 times.
That measures how much the answer would wobble if these `n_paths` were resampled —
it cannot shrink as the simulation gets more accurate, because additional accuracy
requires new *paths*, which the bootstrap never draws. It is consumed downstream
(`model_diagnostics.py:668-674`) and therefore reads like a confidence interval over
reality. It is not one.

QuantLib's answer is `errorEstimate() = sqrt(variance/N)` — the standard error of
the *simulation itself* (`ql/math/statistics/generalstatistics.hpp:215-217`), and it
is what drives the sample count. We have no such quantity.

### D3 — `effective_sample_size` is computed and thrown away

`run_simulation` returns `ess = 1/(Σw²)` (Kish). `MonteCarloResult.effective_sample_size`
is populated at line ~1860 and — verified by grep across `operator1/` — **nothing
reads it**. Its one job should be to say "your 10 000 paths are worth 300 effective
samples", which is exactly the warning that would have caught D1.

### D4 — A dead expression hides the point estimate

`bootstrap_survival_probability:1115` computes `float(np.dot(weights, survival_flags))`
and discards it (bare expression, no assignment). Presumably intended as the weighted
point estimate inside the returned dict.

### D5 — The multivariate simulation is serial and has no error bar either

`run_multivariate_monte_carlo` (line 1907) loops `for _ in range(n_paths)` in Python
with an inner `for t in range(horizon_steps)` — the same shape as the serial sampler,
same 373x available, and it also reports a bare point estimate.

---

## What each project actually does, and what it costs to adopt

### QuantLib — convergence-driven sampling (the most valuable single idea)

`McSimulation::value(tolerance, maxSamples, minSamples)` does not run a fixed
number of paths. It:

1. runs `minSamples` (default **1023**),
2. reads `errorEstimate() = sqrt(variance/N)`,
3. while the error exceeds `tolerance`, computes
   `nextBatch ≈ N·(error²/tolerance²)·0.8 − N`, clamped to `[minSamples, maxSamples]`,
4. raises if `maxSamples` is reached with the error still above tolerance.

Why this matters more than the speedup: it converts `n_paths` from a **guess** into
an **output**. A calm utility and a distressed small-cap would no longer get the
same 10 000 paths; each gets however many it needs to hit a stated precision, and
the precision is reported. It also **bounds the published number's error** — an
error bar that is real, unlike D2's bootstrap.

The batch-sizing formula is exact and cheap to port. `nextBatch` is deliberately
conservative (`·0.8`) and never below `minSamples`, which prevents thrash.

### google/tf-quant-finance — separation and cheap correctness levers

Three patterns, in descending value to us:

- **Sampling and valuation are separate.** `euler_sampling.sample()` returns full
  paths `[num_samples, num_time_steps, dim]`; pricing consumes them. Our
  `simulate_return_paths` already returns paths, so we are mostly aligned — but the
  terminal-value / max-drawdown block re-simulates a *second* path set
  (`_n_tv = min(n_paths, 500)`), which is a wasted simulation that the split design
  makes unnecessary.
- **`ValuationMethod` enum** (`ANALYTIC | MONTE_CARLO | FINITE_DIFFERENCE`). Their
  callers can say *which method produced a number*. We have no equivalent, so
  `source="monte_carlo"` exists only as scattered string literals.
- **`precompute_normal_draws=True`** — normal draws generated once and reused.
  This is the structural fix for our D1-adjacent problem: when the same draws feed
  both the simulation and the weights, there is exactly one place to stabilise.

Also present: **Sobol and Halton low-discrepancy sequences** plus a multivariate
normal sampler over them (`math/random_ops/README.md`) — quasi-Monte Carlo as an
opt-in variance reducer.

### pfhedge (Preferred Networks) — the pluggable study that makes variance reduction measurable

This is the most directly useful *structure* found anywhere, because it makes the
comparison we need into an experiment rather than an argument.

- **`engine` is a parameter, not a constant.** `generate_merton_jump(..., engine=torch.randn)`
  lets the caller swap the normal generator. The library ships
  `engine=RandnSobolBoxMuller()` as a real option.
- **The variance-reduction techniques sit side by side so they can be measured.**
  `random.py` exports `randn_antithetic(...)` and `randn_sobol_boxmuller(...)` — the
  same quantity produced two ways. A test simply runs both and compares.
- **Antithetic sampling is a first-class path, not a flag buried in a loop.** Their
  `randn_antithetic` draws `n//2`, concatenates the negation, and **shuffles** so the
  mirrored pairs are not positionally correlated with the payoff. Ours does neither
  shuffle nor expose the choice.
- **Jump handling is vectorised and numerically careful** — one Poisson draw for the
  whole `[n_paths, n_steps]` grid, and the jump magnitude scaled by `sqrt(n_jumps)`
  (the correct variance for a compound Poisson sum), never against a floored std.

Our own code already names the right references (Merton 1976 for jumps, Hammersley &
Handscomb 1964 for antithetic, Harrison 1985 for reflection). The gap is not the
theory — it is that these choices are invisible, unmeasurable and unvalidated.

---

## Adoption plan (phases, gates, ripple analysis)

Order is deliberate: **D1 first**, because every later phase publishes numbers and
D1 is the only defect that makes those numbers `nan`. Then vectorise (D5/D1 cost),
then the *new* capabilities (D2 convergence, D3 ESS surfacing, QMC).

### Phase 0 — freeze current behaviour as the oracle (no functional change)

Record the serial outputs over many seeds **before** touching anything, so
"equivalent" is a measurement and not a claim.

- Write `tests/test_monte_carlo_equivalence.py` with a helper that runs the current
  implementation across ~12 seeds and captures `survival_probability` per horizon,
  plus the mean/sd of path terminal values.
- Store the baseline in the test as data (small — 4 horizons x 12 seeds).
- **Gate:** test passes on unmodified code. This is the reference the rest of the
  plan is judged against; if it cannot be established, stop.

### Phase 1 — D1: make the weights robust (correctness, changes numbers)

Three changes, all in `monte_carlo.py`, none touching the sampler's draw order:

1. **Log-sum-exp stabilisation** at the `exp` site (line ~1062). Subtract the max
   log-weight across the batch before exponentiating; the normalisation already
   divides by the sum, so the result is mathematically identical and cannot overflow.
   This is standard and must be applied to both the nominal and importance batches.
2. **A return-scale floor** for `RegimeDistribution.std` (sites 436 and 1555). The
   correct floor is derived from the data, not a magic number: e.g. a small fraction
   of the cross-regime return sd (a daily-return std is never `1e-6`). Document the
   chosen constant and why.
3. **Scale or bound the jump term** so a jump cannot exceed a sensible multiple of
   the regime std — the compound-Poisson variance only makes sense relative to the
   diffusion it is added to.

- **Gate (G-D1):** the minimal repro above must go from `inf` to a finite weight;
  and the reproduction from the earlier revert (a fixture that returned `nan` after
  vectorisation) must return a finite probability. Report the **before/after
  probabilities** for every fixture — this phase changes published numbers and that
  change must be stated, not buried.
- **Ripple:** any test asserting a specific survival probability is affected. Enumerate
  them first (`tests/test_phase6_monte_carlo.py`, integration suites) and decide
  per-assertion whether the old value was a lucky artefact of `nan`-avoidance or a
  real expectation.

### Phase 2 — D2: report a real error bar (additive)

Port `errorEstimate() = sqrt(variance/N)`, computed on the **path outcomes** (the
per-path survival indicator or terminal value), not on the bootstrap resamples.

- Add `simulation_standard_error: dict[str, float]` to `MonteCarloResult`.
- Keep the bootstrap (it answers "how variable is this estimate under resampling of
  these paths") but **label both** so the report can distinguish them. Do not delete
  data.
- **Gate:** on a fixture with a known survival rate `p`, the standard error must
  approach `sqrt(p(1−p)/N)` as `N` grows (check at two `N`, e.g. 2k and 20k,
  monotone decreasing). This is a positive control: it proves the number is an error
  bar and not decoration.

### Phase 3 — D3: surface ESS where it can warn

`effective_sample_size` is computed and dropped. Wire it into the point where a
degenerate weight distribution matters.

- If `ess / n_paths` falls below a threshold, log a warning naming the cause
  (weight degeneracy) and set a flag on the result.
- **Gate:** the D1 **pre-fix** condition, replayed after Phase 1, must produce no
  warning; a deliberately degenerate weight vector must produce one. Positive and
  negative control together.

### Phase 4 — vectorise the sampler (performance, no result change)

Now that Phase 0 pins the distribution and Phase 1 removes the overflow, replace the
inner double loop with the measured vectorised form:

- Regime paths: iterate over `n_steps` (not `n_paths × n_steps`), advancing all
  paths together with a cumsum-of-transition-matrix comparison.
- Returns: **one** batched `standard_normal((n_paths, n_steps))` draw, then index
  per-step means/stds by the regime matrix.
- Jumps: one Poisson draw for the whole grid, magnitude scaled by `sqrt(n_jumps)`.
- Barrier reflection and Student-t stay per-path but move out of the innermost loop
  where the maths allows.

- **Gate (G-VEC):** Phase 0's equivalence test must pass — the distribution of
  survival probabilities matches the serial reference within the seed-noise band
  measured during research (`~4.6e-05`), at **two** `n_paths` values, not one
  fixture. Single-fixture agreement is explicitly **not** sufficient (that is the
  trap the earlier revert fell into).
- **Gate (G-SPEED):** record before/after wall time for one full `run_monte_carlo`
  at production `n_paths`. Report the number; if it is not a large improvement the
  phase did nothing.
- **Ripple:** `run_multivariate_monte_carlo` (D5) is a **separate** function; vectorise
  it in its own commit with its own equivalence test, or leave it — but do not claim
  the fix covers it.

### Phase 5 — adaptive sample count (the QuantLib capability, opt-in first)

Implement convergence-driven sampling: `min_paths`, `target_standard_error`,
`max_paths`; loop, read the Phase-2 error bar, size the next batch with QuantLib's
formula. Default to the current fixed behaviour; enable adaptivity per-call, then
consider flipping the default once the error bar is trusted.

- **Gate:** with a loose tolerance the run uses fewer paths than `max_paths`; with a
  tight tolerance it uses more; with an impossible tolerance it raises rather than
  silently returning a low-precision number. All three branches are the contract.

### Phase 6 — the variance-reduction study (this is the pfhedge lesson)

Because Phase 4 makes paths nearly free, the *interesting* question becomes: which
of our shipped techniques actually reduces variance, and by how much?

Adopt pfhedge's structure — make the generator and the technique selectable, then
measure:

- Antithetic **with shuffling** (currently we mirror without shuffle).
- Quasi-MC via `scipy.stats.qmc.Sobol` — **already available locally** (scipy
  1.15.3), no new dependency, matching what both Google and Preferred Networks ship.
- Compare each against plain MC at equal path count on the same fixtures, reporting
  the Phase-2 standard error. Keep the winner; record the losers with their measured
  numbers.

- **Gate:** each technique reports a measured variance reduction or is dropped with
  the measurement that dropped it. "Should help" is not admissible.

---

## Ripple analysis

| Area | Impact | Mitigation |
|---|---|---|
| Published survival probabilities | Phases 1 and 5 change them by design | before/after numbers reported per fixture; this is the modelling decision the earlier revert protected |
| `tests/test_phase6_monte_carlo.py` | 30+ tests, some assert specific values | run first; classify each failure as intended change vs regression |
| Integration/live suites (`test_live_*`) | consume `run_monte_carlo` via stages 5/6 | small `n_paths` there; expect no timing change, check value drift |
| `model_diagnostics.py:668` | reads `survival_probability_mean` | additive fields only; keep existing names |
| `prediction_aggregator.py` (MC section) | consumes survival + drawdown distributions | additive; no signature change |
| `MonteCarloResult` consumers | new fields only | all new fields carry safe defaults (`nan`/empty), never `None` dereference |
| Kaggle bundle | ships `monte_carlo.py` | no credential or path changes; vectorisation is pure numpy |

## Explicitly not adopting, with reasons

- **QuantLib's C++ class hierarchy** (`McSimulation` → `MonteCarloModel` → path
  pricers). Template metaprogramming over a fixed model set buys compile-time
  dispatch, not correctness. The *algorithm* (adaptive error targeting) is the value
  and it ports in ~40 lines without the hierarchy.
- **Control variates.** QuantLib supports them, but a control variate needs a
  correlated quantity with a *known* value. We have no analytic price for "does this
  company survive 252 days", so there is nothing to anchor to. Recorded so it is not
  re-proposed.
- **TensorFlow / PyTorch as a backend.** tf-quant and pfhedge need autodiff for
  calibration we do not do. NumPy reaches the same throughput for this workload
  (measured 373x without a GPU dependency).
- **Brownian bridge.** Real variance reduction when the payoff depends on the whole
  path; ours is terminal-and-barrier. Revisit only if the barrier logic grows.
- **The Qlib MC layer.** It does not exist.

## Cost, and the honest trade

Phases 0-4 are the ones that matter and are individually small. Phase 0 costs a test
file; Phase 1 is three surgical edits with a decisive gate; Phase 4 is one function.
Phases 5-6 are capability additions and can stop after any one of them without
leaving the code worse.

The earlier revert accepted ~37 minutes of suite time to avoid a fast wrong answer.
Phase 1 is what makes the fast answer right; that is why it runs first.

---

## tf-quant-finance: what was taken, measured (2026-12-10)

Re-read Google's `tf_quant_finance.models` at source after the phases landed, to
see what *structure* (not code) was still worth borrowing. Three things were;
one produced a further speedup.

### Taken 1 — draws are a seam, not an inline call

Their `generate_mc_normal_draws` produces the randomness separately from the
dynamics that consume it. Ours now mirrors that with:

- `generate_normal_draws(n_paths, n_steps, rng) -> ndarray`
- `simulate_return_paths(..., normal_draws=...)`

The value is not speed, it is expressibility: quasi-random sequences, common
random numbers across two runs, and a fixed draw under test all become one call
site instead of a sampler rewrite. Shape is validated with a clear error.

### Taken 2 — a prefix sum is a matrix product, and the barrier loop was O(n^2)

Their `cumsum_using_matvec` expresses a cumulative sum as one product with a
lower-triangular matrix of ones. Our barrier reflection recomputed
`np.sum(return_paths[i, :t+1])` **inside** the step loop — O(n^2) in Python per
path. Replaced with an `np.cumsum` running total maintained incrementally.

Measured effect, on top of the phase-4 vectorisation:

| | before | after |
|---|---|---|
| sampler, 10,000 x 252 | 0.415s (248x) | **0.277s (371x)** |
| whole MC test suite | ~109s | **27.9s** |
| full MC suite (all 6 files) | — | **75s** |

Distribution gate re-run after the change: all three configs still inside the
serial oracle's noise band. The optimisation is arithmetic, not modelling.

### Taken 3 — sampling and valuation stay separate (already true)

Their `ValuationMethod` enum (ANALYTIC / MONTE_CARLO / FINITE_DIFFERENCE) is the
one piece worth noting: it makes "which method produced this number" a value.
We have `data_source` on `ResampledCache` in the same spirit. Not added to MC
because nothing currently needs to ask.

### Not taken, with reasons

- **`ItoProcess` / `GenericItoProcess` class hierarchy.** Dispatching over a fixed
  model set buys compile-time structure we do not need at one company / two
  regimes. The *drift/volatility function pair* idea is already implicit.
- **The TensorFlow backend** (`random_type` enums, `times_grid`,
  `precompute_normal_draws`, `swap_memory`). These exist to make sampling
  differentiable and graph-compiled. NumPy at 371x needs none of it.
- **`prepare_grid` / `tolerance` machinery.** Our time grid is one business-day
  index; there is no off-grid problem to solve.

### A note on the antithetic interaction

Their `PSEUDO_ANTITHETIC` draws the pair at generation time. Ours mirrors after
the fact, which is why the bias fixed in phase 6 was possible at all: mirroring a
*path* can invert the drift, while mirroring the *draw* cannot. If this is ever
revisited, generating the antithetic pair at the draw layer (their shape) removes
that whole class of mistake.
