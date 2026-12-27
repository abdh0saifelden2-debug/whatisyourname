# Monte Carlo review: did the tf-quant-finance adoption actually complete?

*2026-12-12. **[V]** = verified this session by reading the code or executing it;
**[D]** = decision with a reason. Answers F-MC in `RESEARCH_STATE.md`.*

**Short answer: two of the three borrowed ideas are real and verified; the third
was built and never wired.** `generate_normal_draws` and
`generate_qmc_normal_draws` exist, are correct, and are **called by nothing in the
pipeline** — only by their own tests. `simulate_return_paths` accepts a
`normal_draws` argument, but its fallback branch calls `rng.normal(...)` directly
instead of the helper it was extracted for. So the seam exists on the *consumer*
side and not on the *producer* side, which means no production run has ever used
it.

---

## PART 0 — What the plan claimed, and what is true

| Claim in `monte-carlo-industry-methods-adoption-plan.md` | Verified status |
|---|---|
| **Taken 1** — draws are a seam: `generate_normal_draws` + `simulate_return_paths(normal_draws=…)` | **PARTIAL** — both exist and the shape contract is enforced (`:962-965`) **[V]**, but see PART 1: the seam is **not connected** |
| **Taken 2** — a prefix sum is a matrix product; the O(n²) barrier loop is gone | **CONFIRMED** **[V]** — `np.cumsum` at `:1012` with the tf-quant note at `:1006-1007`; `cum_returns = np.cumsum(return_paths, axis=1)` at `:1138` |
| **Taken 3** — sampling and valuation stay separate | **CONFIRMED as "already true"** **[V]** — `data_source` is a real field on the resampler (`cache_handler.py:1739`, set at `:1782/:1824/:1870/:2187`). Not added to MC, as the plan says, because nothing asked |
| Phase 4 vectorisation, 248x → 371x | **CONFIRMED as structure** **[V]** — the regime path advances all paths together (`np.cumsum(transition_matrix, axis=1)` at `:933`), no `n_paths × n_steps` Python loop |
| Phase 6 antithetic bias fixed | **CONFIRMED** **[V]** — the fix and its measurement are in `monte-carlo-weight-overflow-fix.md` PART 6 |
| Phase 5 adaptive sample count | **CONFIRMED present** **[V]** — `run_monte_carlo_adaptive` (`:2477`), `adaptive_n_paths_for_error` (`:2460`) |

---

## PART 1 — The gap: a seam with one end unattached **[V]**

### The measured facts

```
generate_normal_draws        defined :719    called elsewhere : 0
generate_qmc_normal_draws    defined :735    called elsewhere : only tests/test_qmc_draws.py
simulate_return_paths        accepts normal_draws (:851), consumes it (:960-966)
                             but its else-branch calls rng.normal(_z_means, _z_stds)  (:968)
```

So:

- **Producer side: not wired.** Nothing calls either generator in production.
  `run_simulation` reaches `simulate_return_paths` without `normal_draws`, taking
  the `:968` branch.
- **Consumer side: wired.** The `normal_draws` parameter is validated, shape-checked,
  and applied as `_z_means + _draws * _z_stds` — correct.

The consequence is precise: **the capability the seam was built for does not
exist in any run.** Quasi-random sequences, common random numbers across two
runs, and a fixed draw under test are all still "not expressible at one call
site", which is the exact sentence the plan used to justify the work.

### Why this matters beyond tidiness

The QMC implementation carries a hard-won correction. `monte-carlo-weight-
overflow-fix.md` records that the first QMC formulation was **wrong and worse
than pseudo-random** (1-D Sobol reshaped into `(paths, steps)`), and that
measuring it required a ground truth because the naive check reported a 99%
"variance reduction" for the *biased* version. That is real, expensive knowledge —
and it is currently reachable only from a test file.

### Why it is not a "dead code, delete it" case

Different from the functions deleted earlier this session. This one:

- is **correct** (verified by its own 11 tests against a 200k-path ground truth),
- has a **consumer that accepts its output** and validates shape,
- was built to make three named capabilities expressible, and
- is referenced in two plan documents as delivered.

The defect is a **missing call site**, not dead weight. The honest options are to
wire it or to record it as unshipped — deleting it would discard the correct
implementation and its correction.

---

## PART 2 — The specific wiring that is missing

### 2.1 `simulate_return_paths`' fallback should call the generator **[V]**

```python
else:
    _z = rng.normal(_z_means, _z_stds)      # :968  <- bypasses the seam
```

**[D] The subtlety that makes this non-trivial:** the current line draws with
**per-cell means and stds already applied** (`rng.normal(_z_means, _z_stds)`),
whereas the seam's contract is **raw standard normals** (`[effective_n, n_steps]`)
transformed by `_z_means + draws * _z_stds`. Those are equivalent only if the
generator produces standard normals with the right shape. So the wiring is:

```python
else:
    _draws = generate_normal_draws(effective_n, n_steps, rng)
    _z = _z_means + _draws * _z_stds
```

which must produce a **bit-identical or distributionally-identical** result to
`rng.normal(_z_means, _z_stds)`. **[D] Bit-identical is not achievable** without
matching NumPy's internal ziggurat call pattern; the gate is therefore the
existing distribution-equivalence method (G-VEC in the overflow plan): same
seeds, compare means/stds against the serial oracle's noise band. That gate
already exists and was used for the phase-4 change.

### 2.2 Then QMC becomes reachable — and that is the point

Once 2.1 lands, `generate_qmc_normal_draws` can be passed at one call site
instead of requiring a sampler rewrite. **[D] It should still be opt-in**, because
it changes the sampling scheme and therefore the numbers; the plan's own
measurement showed the correct QMC formulation is *more* accurate but different.

### 2.3 What must NOT change

- The antithetic interaction the plan already flagged: **mirroring happens after
  the draw**, so a QMC draw that is mirrored must still be tested for the same
  drift-inversion class. The plan's own note says generating the pair at the draw
  layer "removes that whole class of mistake" — that is a *second*, larger change
  and is **out of scope** here.

---

## PART 3 — Ripple analysis

### R1. Is `run_simulation`'s randomness path shared with the multivariate MC? **[V]**

`run_multivariate_monte_carlo` (`:2256`) draws its own
`rng.standard_normal((horizon_steps, len(available)))` at `:2385` — a **different**
shape convention. So there are **two** draw paths, and wiring the seam fixes only
the univariate one. Recorded rather than silently left half-done.

### R2. Does anything depend on the exact draws? **[V]**

`tests/test_monte_carlo_weight_overflow.py` pins finite values and ESS>0;
`tests/test_phase6_monte_carlo.py` (69 tests) pins behaviour. Distribution gates
compare against a captured serial oracle. So the equivalence check exists and is
the right gate.

### R3. Second pass — what the first missed

- **`generate_normal_draws` returns `rng.standard_normal((n_paths, n_steps))`**
  (`:732`) — i.e. it *is* just the call it should replace. So the "seam" is
  currently a rename of one expression. Its value is entirely in the fact that a
  *different* implementation (QMC) can be substituted; unwired, it is a
  two-line indirection with no caller.
- **The `normal_draws` path is exercised by tests**, so it is not broken — it is
  simply never reached in production. A test asserting "production passes draws"
  would have caught this; none exists.
- **`run_simulation` has no `draws` parameter**, so even a caller wanting QMC
  cannot ask for it. Adding it is part of the wiring, not an extra.

### R4. Third pass — still missing

- No documentation states the seam is unwired. Both plan documents describe it as
  delivered. That is the failure this whole ledger exists to correct.

---

## PART 4 — Execution order and gates

| # | Step | Gate |
|---|---|---|
| 1 | `simulate_return_paths` fallback calls `generate_normal_draws` | distribution-equivalence vs the serial oracle (G-VEC method), same seeds |
| 2 | `run_simulation` gains an optional `draws` parameter, forwarded | a run with draws supplied uses them (observable in the returned paths) |
| 3 | A test asserting **production reaches the seam** | fails against pre-wiring code |
| 4 | `run_monte_carlo` accepts `sampling="pseudo" \| "qmc"`, default pseudo | default is byte-identical to today; QMC is opt-in |
| 5 | Record which sampler produced a run in `MonteCarloResult` | a new field, additive |
| 6 | Document the multivariate path as separately unwired | noted in the module docstring |

Step 1 is the substantive fix; 2-5 make the capability reachable and visible;
6 is honesty about the remaining half.

---

## PART 5 — Verification

```bash
ruff check . && ruff format --check .

# the seam must be reachable
.venv/bin/python -c "
import inspect
from operator1.models import monte_carlo as mc
src = inspect.getsource(mc.simulate_return_paths)
assert 'generate_normal_draws(' in src, 'the fallback still bypasses the seam'
print('seam wired')
"

# distribution equivalence
.venv/bin/python -m pytest tests/test_monte_carlo_weight_overflow.py tests/test_qmc_draws.py tests/test_phase6_monte_carlo.py -q
# full suite -> CI
```

Acceptance criteria:

1. `simulate_return_paths`' no-draws path calls `generate_normal_draws`.
2. Distributions match the pre-change serial oracle within its seed-noise band,
   for plain, tilted and jumps configs.
3. A QMC run is expressible through a parameter, and its result differs from
   pseudo-random in the direction the existing QMC tests already measured.
4. Default (`pseudo`) is byte-identical to today.

---

## PART 6 — What this review does NOT claim

- It does **not** claim the MC implementation is wrong. Phases 1-6 are real, and
  the phase-4 vectorisation and phase-6 bias fix are verified here.
- It does **not** claim the seam was pointless — it claims it is **unconnected**,
  which is a different and smaller statement.
- It does **not** propose changing the sampling scheme by default.