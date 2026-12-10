# Qlib institutional-rigor adoption — provenance, artifact trust, segments, log filtering

## Scope decision (what this plan does and does not do)

Read from Qlib's actual source: `qlib/utils/mod.py`, `qlib/workflow/recorder.py`,
`qlib/log.py`, `qlib/data/dataset/__init__.py`.

**Adopting four patterns** (each targets a defect we have observed or a gap we
can name concretely):

| # | Qlib pattern | Our gap | Priority |
|---|---|---|---|
| P1 | `MLflowRecorder.start_run` logging `git diff`/`git status`/`argv`/env | We capture **none** of it. The F1 fix was *lost locally* and only recoverable by diffing a Kaggle bundle. | highest |
| P2 | `RestrictedUnpickler` + explicit `trusted` flag | `pickle.load` on 4 sites from `cache/`, which is shipped to Kaggle | high |
| P3 | `DatasetH.segments` — named `{train, valid, test}` windows | `walk_forward.py` uses ad-hoc windows; "which window is this?" is implicit | medium |
| P4 | `LogFilter` — regex suppression of messages | Per-stage verbosity requires editing call sites | low |

**Not adopting, with reasons recorded** (so this is not re-litigated later):
`init_instance_by_config` (fixed model set — a config typo selecting a different
model is a worse risk than the flexibility is worth), `try_kwargs` fallback
(hides the exact `TypeError` we fixed previously), `MetaLogger` metaclass,
`find_all_classes` pkgutil walk (our frozensets deliberately state how each model
is fed), `class_casting`, MongoDB `TaskManager`.

---

## P1 — Run provenance capture

### The defect this fixes

When the PIT alignment work was recovered on 2026-12-07, the only record of what
had been shipped was the Kaggle bundle in `cache/kaggle/`. There is no in-repo
answer to "what code produced this run?" — verified: `grep` for `git diff`,
`git rev-parse`, `sys.argv` across `operator1/monitoring/` returns nothing.

Qlib's comment states the reason precisely: *"Mlflow only log the commit id…
but usually user will have a lot of uncommitted changes."* Our tree is dirty
essentially always, so a commit id alone would be misleading.

### New file: `operator1/monitoring/provenance.py`

Follows the established `prediction_ledger.py` / `model_run_log.py` conventions:
append-only JSONL, best-effort, never able to fail a run.

```python
SCHEMA_VERSION = 1
PROVENANCE_PATH = Path("cache") / "run_provenance.jsonl"


def capture(
    *,
    run_id: str = "",
    argv: list[str] | None = None,
    extra: dict[str, Any] | None = None,
    path: Path | str | None = None,
) -> dict[str, Any]:
    """Record what code and environment produced this run."""
```

Records, each field individually guarded so one failure cannot lose the record:

- `schema_version`, `recorded_at` (UTC ISO), `run_id`
- `git_commit`, `git_branch`, `git_dirty` (bool)
- `git_status` — `git status --porcelain`, **truncated to 200 lines**
- `git_diff_sha256` + `git_diff_bytes` — a *hash and size*, not the diff body
- `argv` (the process argv), `cwd`
- `python_version`, `platform`
- `package_versions` — only our declared deps present in the env
- `env_subset` — **allowlisted keys only**, never the whole environment

### Why a hash, not the diff body

A full `git diff` can be megabytes and can contain secret-looking strings from
config edits. A sha256 + byte count answers "is this the same code as that run?"
without shipping source or growing the ledger unboundedly. The *file list* from
`git status --porcelain` is included because that is what made bundle-diffing
possible; the diff content is not.

### Secret hygiene — the part that must not be got wrong

`env_subset` uses an **allowlist**, never a denylist:

```python
_ENV_ALLOW = ("OP1_RUN_STATE_DIR", "OP1_LOG_FILE", "OP1_KAGGLE", "PYTHONHASHSEED")
```

A denylist (`if "KEY" in name: skip`) fails the moment someone introduces
`GEMINI_API_KEY_V2`. An allowlist fails safe.

The record also passes through `operator1.secrets_loader.scrub` if such a helper
exists; otherwise a local `_redact()` masks any value whose key matches
`(?i)(key|token|secret|password|credential)` before writing. Verified below
whether that helper exists.

### Wiring — exactly one call site

`main.py`, immediately after `_run_dir` is computed (line ~2956) inside the
staged-runner block, and **not** inside any `try` that would swallow it:

```python
from operator1.monitoring.provenance import capture as _capture_provenance

_capture_provenance(run_id=os.path.basename(_run_dir), argv=sys.argv)
```

`capture()` itself is internally best-effort and returns the record (or a
minimal failure record), so no surrounding `try` is needed — but the call is
still wrapped so a provenance bug can never abort a run.

Also called once by `run.py` before it execs `main.py`? **No** — `run.py` spawns
`main.py` as a subprocess, so `main.py` is the single writer. Two writers would
double-count. `run.py` passes nothing; `main.py` sees its own `argv`.

### Consumers

- `render(records) -> str` producing a compact table for the dashboard/CLI.
- A `--provenance` flag on `main.py` that prints the last N records and exits.
  *(Only if the flag can be added without disturbing existing parsing — verified
  in the ripple section.)*

### Tests: `tests/test_provenance.py`

1. `test_record_has_required_fields` — schema, commit keys present.
2. `test_env_allowlist_does_not_leak_secrets` — set `GEMINI_API_KEY=xyz` in env,
   assert `"xyz" not in json.dumps(record)`.
3. `test_git_status_is_truncated` — monkeypatch `subprocess` to return 500 lines,
   assert ≤200 stored and a `truncated: true` marker.
4. `test_diff_is_hashed_not_stored` — assert no `"diff"` body key, but a sha256.
5. `test_capture_never_raises` — monkeypatch `subprocess.run` to raise; capture
   still returns a record with `git_error` set and does not propagate.
6. `test_append_is_jsonl` — two captures produce two parseable lines.
7. `test_outside_git_repo_still_records` — git fields null, `git_error` set,
   everything else intact.

---

## P2 — Restricted unpickling

### The defect

`operator1/pipeline_state.py` calls bare `pickle.load` at four sites:

| line | what | source |
|---|---|---|
| 401 | `state_{sub_stage}.pkl` | run dir |
| 474 | `{freq}_result.pkl` | run dir `/mf` |
| 489 | `{freq}_context.pkl` | run dir `/mf` |
| (3rd) | `_result` variant | run dir `/mf` |

Those directories are `cache/…`, which is uploaded as a Kaggle dataset and
downloaded onto Kaggle. Unpickling a file from a dataset is arbitrary code
execution if that dataset is ever tampered with or replaced.

### New: `operator1/safe_pickle.py`

Modelled on Qlib's `RestrictedUnpickler`, but narrower — we know exactly which
types we persist:

```python
# Allowlisted globals: our own result dataclasses, numpy, pandas, datetime,
# builtins. Anything else raises UnpicklingError with a message naming the
# offending module and how to opt out.
class RestrictedUnpickler(pickle.Unpickler): ...


def restricted_load(fileobj_or_path) -> Any: ...
def load_trusted(fileobj_or_path) -> Any: ...  # explicit escape hatch
```

Behaviour, taken from Qlib:
- `trusted` **defaults to False**;
- a restricted-load failure raises a specific error naming the blocked global,
  rather than silently retrying with the unsafe loader (Qlib's docstring is
  explicit: *"Implementations must not silently retry restricted loads with an
  unrestricted loader"*);
- `load_trusted` emits a `UserWarning` each time.

### Rollout risk — this is the part that needs care

Our checkpoints contain **fitted sklearn/torch models** (the code even salvages
`ForwardPassResult.model_states` by stripping them). An allowlist that misses a
type will break resuming from a checkpoint — a silent, late failure.

Therefore the plan is **not** a hard switch:

1. Add `safe_pickle.py` with a **permissive-but-explicit** allowlist covering
   numpy, pandas, sklearn, torch (module prefixes), dataclasses, `datetime`,
   `pathlib`, and `operator1.*`.
2. Add `OP1_UNSAFE_PICKLE=1` as the documented escape hatch, warning loudly.
3. Convert the four sites.
4. Add a test that **round-trips a real checkpoint**: save a `PipelineState`,
   load it back through the restricted loader. If a type is missing, this test
   fails loudly at CI time rather than at resume time.

If step 4 cannot pass with a reasonable allowlist, the fallback is to keep
`pickle.load` but require an explicit opt-in constant in the file — and to say
so in the plan rather than pretend.

### VERIFIED BEFORE IMPLEMENTING (this is why the allowlist is tractable)

I enumerated the globals a real checkpoint references, rather than guessing:

| checkpoint | globals referenced |
|---|---|
| `Q_result.pkl` / `D_result.pkl` / `M_result.pkl` / `W_result.pkl` (shipped to Kaggle) | 2 distinct: `FrequencyResult`, `FrequencyContext` |
| `state_9.pkl` holding a real `ResampledCache` (pandas DataFrame inside) | 11 distinct: `ResampledCache`, plus pandas/numpy reconstruction internals — `DataFrame`, `BlockManager`, `_unpickle_block`, `_reconstruct`, `ndarray`, `dtype`, `slice`, `_new_Index`, `Index`, `RangeIndex` |

Every one of those falls under a small, known set of module prefixes. So the
allowlist is `operator1.*`, `pandas.*`, `numpy.*`, a builtins subset,
`datetime`/`pathlib`/`collections`, and sklearn/torch by **string prefix** (so
torch being absent does not break the import). That is a bounded, testable list
— not the open-ended problem it would be if checkpoints held arbitrary fitted
model objects by reference.

### Not changed

`save()` continues to use plain `pickle.dump` — writing is not the threat; the
threat is reading an artifact whose provenance you do not control.

### VERIFIED: two plan premises

- `operator1/secrets_loader.py` has **no** `scrub`/`redact`/`mask` helper, so
  `provenance.py` must carry its own `_redact()`.
- `WalkForwardResult` stores only lists/dicts/ints, so adding `Segments` as a
  *parameter* cannot affect its serialization.

---

## P3 — Named segments for walk-forward

### Current state

`walk_forward.py` walks day-by-day from `_MIN_HISTORY_DAYS = 60` to the end with
an implicit "always expanding" window. `retrain_dates` records switch points.
There is no declarative statement of what the training window *is*.

### Change

Add a small value object in `walk_forward.py` (not a new module — it has one
consumer):

```python
@dataclass(frozen=True)
class Segments:
    """Named time windows, Qlib-style.

    Explicit so "which window is this?" has an answer, and so the PIT rule has
    one place to live: a training window must not include data from after the
    day being predicted.
    """

    train_start: pd.Timestamp
    train_end: pd.Timestamp | None  # None = expanding window
    valid: tuple[pd.Timestamp, pd.Timestamp] | None = None

    def train_slice(self, at: pd.Timestamp) -> slice: ...
    def describe(self) -> str: ...
```

`run_walk_forward` gains an **optional** `segments: Segments | None = None`.
Default `None` reproduces today's behaviour exactly. When supplied,
`train_slice(day)` bounds the fitting history.

**This is additive, not a behaviour change** — the existing path is untouched
and all current tests must pass unmodified. It gives the PIT-safe window
definition a home without re-litigating the loop.

---

## P4 — Log filtering (`LogFilter`)

Add to `operator1/logging_setup.py`:

```python
def suppress(pattern: str | Sequence[str], *, logger: Logger | None = None) -> Iterator[None]:
    """Context manager: drop records whose message matches *pattern*."""
```

Implemented as a `logging.Filter` installed on the handler for the duration,
removed in `finally`. Mirrors the existing `log_level()` context manager's
shape so the module stays coherent.

No production call sites changed in this change — it is infrastructure plus a
test. Adding suppressions is a separate, reversible decision.

---

## Ripple analysis (first pass)

| Area | Impact | Action |
|---|---|---|
| `main.py` | one `capture()` call + optional `--provenance` flag | additive |
| `run.py` | **none** (subprocess; must not double-write) | verify only |
| `pipeline_state.py` | 4 load sites change loader | medium risk → round-trip test |
| `walk_forward.py` | new optional kwarg, default None | additive |
| `logging_setup.py` | new context manager | additive |
| `cache/` contents | new `run_provenance.jsonl` | must be Kaggle-excluded |
| Kaggle bundle | new file could ship to the dataset | check `_PUBLISH_ALLOW` |
| dashboard | could show provenance later | out of scope |
| tests | 3 new test files | additive |
| `plans/` | this plan + map update | in-place |

### Second pass — what the first pass missed

1. **`cache/` is uploaded to Kaggle.** `run_provenance.jsonl` will be swept into
   the dataset unless excluded. It contains `git status` (file names) and
   `argv` — not secrets, but noise, and it grows. → **Decision:** write it under
   the *run* directory (`{output_dir}/{company}_{date}/provenance.jsonl`), not
   the global `cache/`. That is per-run, naturally bounded, and already excluded
   wherever run dirs are. Falls back to `cache/run_provenance.jsonl` only when
   no run dir is known.

2. **`_run_dir` is computed inside the `if not args.skip_models:` block.** If
   models are skipped, there is no run dir and no provenance call. That is
   wrong — a `--skip-models` run is still a run worth recording. → **Decision:**
   compute the run dir *before* the branch (it is a pure string expression) and
   capture unconditionally.

3. **`git` may not be installed** on Kaggle. `subprocess` must be wrapped, and
   the record must carry `git_error` rather than omitting the field.

4. **`sys.argv` can contain a secret** if someone passes `--api-key xyz`. →
   **Decision:** redact any argv token following a flag matching
   `(?i)(key|token|secret|password)`, and any token that looks like a key
   (≥32 chars, no spaces). Record `argv_redacted: true`.

5. **`pickle` allowlist vs. `pathlib.Path`/`PosixPath`** — checkpoints contain
   `Path` objects in nested dataclasses. Missing this breaks every resume. →
   included explicitly in the allowlist and covered by the round-trip test.

6. **Existing `config.json` already stores run identity.** Adding provenance
   must not duplicate or contradict it. → `config.json` is the human-readable
   summary; provenance is the tamper-evident record. Keep both, and have
   `capture()` also write a one-line `provenance.json` beside `config.json` for
   eyeballing.

7. **`_PUBLISH_ALLOW`** — verify the new module is importable on Kaggle (it has
   no new dependencies, so it should be).

8. **`ruff`**: new modules must be clean, and I must re-check the whole tree
   afterwards since we just brought it to zero.

9. **`safe_pickle` + `torch`** — torch is an optional dependency. The allowlist
   must reference torch lazily (string module prefixes, not imports), or
   importing `safe_pickle` will fail where torch is absent.

10. **The four `pickle.load` sites are not all the same risk.** `state_*.pkl` is
    written by us in the same run; `mf/*.pkl` likewise. The genuine risk is a
    *downloaded* dataset. → apply to all four for consistency, but the round-trip
    test is what proves safety, not the reasoning.

### Third pass — anything still missing?

- `provenance.py` must not import pandas or numpy (it runs at startup, before
  data work) — stdlib only. ✅
- `walk_forward.Segments` must not break the `WalkForwardResult` dataclass
  serialization in `pipeline_state` — it is not stored on the result. Verify.
- `logging_setup.suppress` must restore the handler state on exception (use
  `try/finally`, same as `log_level`). ✅
- Ensure no circular import: `monitoring/provenance.py` must not import
  `pipeline_state` or `main`. ✅ (stdlib + optional secrets_loader import inside
  the function)

---

## Verification plan

1. `ruff check` + `ruff format --check` on every touched file, then the whole tree.
2. New tests: `test_provenance.py` (7), `test_safe_pickle.py` (4),
   `test_walk_forward_segments.py` (3), `test_logging_suppress.py` (2).
3. Targeted suites: `test_run_control.py`, `test_pipeline_state*`,
   `test_phase3_features.py`, `test_walk_forward*`.
4. **Full suite** must stay at 1748 passed / 90 skipped / 0 failed.
5. Manual: run `capture()` in a temp dir outside git; inspect the JSON line.
6. Confirm `GEMINI_API_KEY` planted in the env does not appear anywhere in the
   written file (`grep` the artifact).

## Deliverables

- New: `operator1/monitoring/provenance.py`, `operator1/safe_pickle.py`
- Modified: `main.py` (one call + flag), `operator1/pipeline_state.py` (4 loaders),
  `operator1/models/walk_forward.py` (optional), `operator1/logging_setup.py`
- New tests (4 files)
- Updated: `plans/complete-data-flow-and-model-contract-map.md` (new section)
---

# IMPLEMENTATION RECORD (2026-12-09)

## What was built

| File | Status | Notes |
|---|---|---|
| `operator1/monitoring/provenance.py` | new, 397 lines | stdlib only; never raises |
| `operator1/safe_pickle.py` | new, 183 lines | allowlist derived from measured globals |
| `tests/test_provenance.py` | new, 21 tests | secrets, truncation, failure isolation |
| `tests/test_safe_pickle.py` | new, 10 tests | real round-trip + refusal |
| `tests/test_segments_and_suppress.py` | new, 10 tests | additivity + no-look-forward |
| `operator1/pipeline_state.py` | 3 load sites converted | `pickle.load` -> `restricted_load` |
| `operator1/models/walk_forward.py` | `Segments` added | optional param, `train_slice` enforced |
| `operator1/logging_setup.py` | `suppress()` added | `@contextmanager`, restores on exception |
| `main.py` | `capture()` wired | run_dir hoisted above the `--skip-models` branch |

## Two bugs the tests caught in my own implementation

1. **`suppress()` was missing its `@contextmanager` decorator.** A generator
   function returned a bare generator, so `with suppress(...)` raised
   `TypeError`. Caught by `test_suppress_drops_matching_records`; fixed.
2. **`restricted_load` contained dead code** — `RestrictedUnpickler if False
   else None`. Spotted on review before it ran; replaced with an explicit
   `None` plus a comment saying what `None` means.

## Verified end-to-end (not just unit-tested)

```
commit: 2e414b0547e3   branch: feature/hygiene-typecheck-loop-closure
dirty: True            files: 200
diff sha256: 74d86d4b476a6a7a
sk-SECRET in file:       False     (argv --api-key redacted)
sk-DO-NOT-WRITE in file: False     (unknown env key not recorded)
argv_redacted: True
```

That is precisely the record whose absence forced the bundle-diff recovery.

## Deliberate non-change: legacy backtest scripts

`run_full_backtest_part{1..4}.py` and `run_lean_backtest.py` still call bare
`pickle.load`. They are **not** part of the shipped pipeline, they load only
files they wrote themselves in the same working session, and each already wraps
the load in `try/except` with a graceful empty-result fallback. Adding an
`operator1` import to a standalone script that may run outside the package is a
worse trade than the theoretical risk. Recorded here so the omission is a
decision, not an oversight.

## Test results

| Suite | Result |
|---|---|
| `test_provenance.py` | 21 passed |
| `test_safe_pickle.py` | 10 passed |
| `test_segments_and_suppress.py` | 10 passed |
| affected + phase3 + run_control | 85 passed |
| pipeline_state / checkpoint / resume / staged | 47 passed, 0 failed |
| `ruff check` (whole tree) | 0 errors |

---

# INVESTIGATION: the slow tests (2026-12-09)

## Finding — where the 37 minutes go

`pytest --durations=30` on the full suite, then `cProfile` on the culprit:

| Test | Time |
|---|---|
| `test_mc_survival_monotonically_non_increasing` | 99.1s |
| `test_mc_drawdown_not_nan` | 75.1s |
| `test_mc_runs_without_crash` | 37.0s |
| `test_mc_survival_probability_in_range` | 34.8s |
| **total** | **246s** |

All four are `TestL3MonteCarloOnSynthetic` in `tests/test_integration_l3_temporal.py`.
They dominate: the next slowest test is 2.2s.

`cProfile` identified the cause precisely — **not** `n_bootstrap`, which I first
assumed and disproved (1000 vs 20 bootstrap iterations differed by 2.5s):

```
92070  8.560  30.702  scipy/stats/_distn_infrastructure.py:1059(rvs)
1320  11.718  13.650  monte_carlo.py:609(_simulate_regime_path)
```

**92,070 individual `scipy.stats.rvs()` calls** — one per (path, step) — plus
1,320 calls to `_simulate_regime_path`, each of which loops `n_steps` times on
`rng.choice`. These are embarrassingly parallel and were written serially.

Measured: 50,400 scalar `rvs()` draws take 3.53s; the same draws in one
vectorised call take 0.002s (**2230x**).

## What I did, and why I reverted it

I vectorised the sampling. It worked: 40s → 5.2s. **But it changed results**,
and not benignly:

- the original returns `0.0` for all four horizons on the test cache;
- my version returned `0.0, 1.0, nan` across horizons, with
  `RuntimeWarning: overflow encountered in exp`.

Investigating that divergence surfaced a **pre-existing defect** that the
serial code masks:

`run_monte_carlo` injects crisis-archetype regimes whose importance-sampling
weights are computed as `log p_nominal - log p_tilted`, summed over the horizon.
Because `std` can be forced to `max(_bo_std, 1e-6)` by the burn-out override,
`(z - mean) / std` reaches ~1e6, and the summed log weight reaches **+133,313**
at a 252-day horizon. `exp(133313)` overflows, `w_sum` becomes `inf`, and the
normalised weights become `nan`.

The serial implementation produces the same absurd per-sample term, but the RNG
draw order differs enough that its log weights stayed negative in this fixture —
so it returned `0.0` rather than `nan`. That is luck, not correctness: the
weight scheme is unsound whenever a regime's `std` is far below its `mean`.

**Decision: reverted.** Fixing this properly means changing the importance
sampling estimator (e.g. normalising log weights by subtracting the max before
`exp`, or refusing `std` below a return-scale floor), which alters published
probability numbers. That is a modelling decision, not a performance fix, and it
must not be smuggled in under "make tests faster".

## What should happen instead (not done here)

Two separate, individually-justified changes:

1. **Performance**: vectorise `simulate_return_paths` (the 2230x is real and the
   draw semantics are preserved). Verify by asserting the *distribution* of
   survival probabilities matches the serial version over many seeds, not a
   single fixture.
2. **Correctness**: fix the importance-weight overflow — subtract
   `log_weights.max()` before `exp`, and add a return-scale floor to
   `RegimeDistribution.std` (the existing `1e-6` floor is 4 orders of magnitude
   below any plausible daily-return std). This is a modelling change and needs
   its own before/after comparison.

Doing (1) without (2) turns a lucky `0.0` into a `nan`, which is strictly worse
for the user.

## Cost accepted

The suite stays at ~37 minutes until (1) and (2) are done together. That is the
honest trade: a slow correct test beats a fast wrong one.

---

# THE `run_*.py` SCRIPTS — verdict (2026-12-09)

You asked whether these are regular runners or dead weight. They are **dead
weight**, and here is the evidence.

## What each one actually is

| file | what it is | status |
|---|---|---|
| `run.py` | the interactive launcher (menus -> `main.py`) | **keep** — the real entry point |
| `backtest_runner.py` | the staged backtest runner with `--stage` / `--run-dir` / `--resume` | **keep** — the real runner |
| `run_backtest_staged.py` | supervisor that spawns `backtest_runner.py` per sub-stage | **redundant** — now a wrapper over the wrapper |
| `run_full_backtest_part1..4.py` | a **Roo-agent workaround**: "RUNNING INSTRUCTIONS (for Roo agents in new chats)" | **delete** |
| `run_lean_backtest.py` | "evades per-process timeouts by ensuring each sub-stage starts with a fresh timeout window" | **delete** |

## Why `run_full_backtest_part1..4.py` are not runners

Its own header says the quiet part out loud:

```
FULL BACKTEST PART 1 of 4: Regime + Causality + Fast Models
RUNNING INSTRUCTIONS (for Roo agents in new chats):
   If not, run: python backtest_runner.py --stage 1 --market ...
   python run_full_backtest_part1.py   # Regime, Granger, TE, Cycle, Patterns, ...
```

So the script **tells you to use `backtest_runner.py` first**, then runs the same
models again by hand. Verified duplication — every model it drives also exists in
the real stage modules:

| model | in part-scripts | in stage modules |
|---|---|---|
| `compute_dual_regimes` | 1 | 2 |
| `compute_granger_causality` | 1 | 2 |
| `compute_transfer_entropy` | 1 | 2 |
| `run_cycle_decomposition` | 1 | 2 |
| `detect_patterns` | 1 | 4 |
| `run_monte_carlo` | 1 | 2 |
| `run_copula_analysis` | 1 | 2 |
| `build_conformal_result` | 1 | 2 |
| `find_historical_analogs` | 1 | 2 |
| `run_particle_filter` | 1 | 2 |

It is a 2,300-line second implementation of stages that already exist, written to
fit a 300-second agent timeout. It is also **untracked** (`part2`, `part3`,
`part4` are not in git at all; only `part1` is). That is not a runner — that is
scratch work someone left in the root.

## Why `run_lean_backtest.py` is not a runner either

Its docstring: *"This evades per-process timeouts by ensuring each sub-stage
starts with a fresh timeout window."* Self-restarting to dodge a timeout is an
environment workaround. `backtest_runner.py` already checkpoints per stage and
resumes, which is the supported answer.

## Recommendation (not executed — needs your go-ahead)

Delete `run_full_backtest_part1..4.py` and `run_lean_backtest.py`; keep `run.py`
and `backtest_runner.py` as the two entry points. `run_backtest_staged.py` is a
judgement call: it wraps `backtest_runner.py`, so it is redundant, but it is
tracked and documented, so removing it is a separate decision.

Rationale for not doing it silently: three of the five are untracked local files,
and deleting a tracked runner changes how the project is invoked. That is a
user-facing interface decision.

---

# ADOPTED FROM Qlib: strict config loading (2026-12-09)

## The gap, with evidence

Qlib's `Serializable` and its config machinery treat a malformed config as a hard
error. Ours did not -- and it had already bitten us:

> Three duplicated top-level blocks in `config/scoring_weights.yml` left **18
> config keys** silently dead. `yaml.safe_load` keeps the last occurrence and
> discards the earlier one, with no error, no warning, and no symptom other than
> a value being absent.

A duplicate-key check was written for that one file. Verified: it existed **only**
in `operator1/scoring_weights.py`. The other **14** config files went through
`config_loader.load_config`, which used plain `yaml.safe_load`.

Proven directly:

```python
yaml.safe_load("section:\n  a: 1\nsection:\n  b: 2\n")
# -> {'section': {'b': 2}}      'a' is gone, silently
```

## What changed

`operator1/config_loader.py` gained:

- `DuplicateKeyError(ValueError)` -- catchable as `ValueError` for existing callers
- `_UniqueKeyLoader` -- a `SafeLoader` whose mapping constructor rejects a
  repeated key and reports the line number plus *why* it matters
- `load_yaml_strict(path)` -- the one implementation

`load_config()` now uses it, so all 15 config files are protected.

Three other direct config reads were routed through the same loader rather than
keeping four copies:

| file | config read |
|---|---|
| `operator1/types.py` | `config/field_registry.yml` |
| `operator1/hedge_fund/helpers.py` | `config/hedge_fund_weights.yml` |
| `operator1/clients/ohlcv_provider.py` | `config/market_benchmarks.yml` |

## Verified

- all **15** shipped configs load unchanged through the strict loader (`ok=15 fail=0`);
- a duplicated key now raises with the line number and an explanation;
- the three rewired consumers still return their values
  (`field_registry` loads, `quarterly_lookback` = 8, benchmarks load);
- **11 new tests** in `tests/test_config_strictness.py`, including one that
  asserts *plain* `yaml.safe_load` still drops the duplicate -- so the premise is
  recorded and the guard cannot become cargo cult;
- 57 tests pass across the config-affected suites; ruff clean across the tree.

## Note on the other Qlib pattern considered

`qlib/utils/serial.py::Serializable` replaces ad-hoc "try to pickle, else strip
non-picklable sub-fields" logic with declarative `include_attr` / `exclude_attr`
/ `dump_all` rules resolved by priority. Our equivalent lives in
`pipeline_state.save()` and is genuinely messier.

**Not adopted in this change.** It rewrites how every checkpoint field is chosen,
which touches resume semantics across stages 1-7. It deserves its own change with
a before/after comparison of what each checkpoint actually contains, not a
ride-along on a config fix.
