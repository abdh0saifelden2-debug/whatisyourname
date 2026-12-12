# Plan: what `backtest_runner.py` is for, and what Qlib offers it

*2026-12-12. Status: PLAN — not implemented. **[V]** = verified this session with
the measurement shown; **[D]** = design decision with its reason.*

**Nothing is destroyed.** The CLI, the stage numbering, the disk-state format and
`run_backtest_staged.py`'s subprocess contract all survive. This plan says what
to add around them and what to extract from them — and it names the one thing
that should *not* be replaced, with the measurement that justifies keeping it.

---

## PART 0 — What `backtest_runner.py` actually is **[V]**

Its own docstring states the purpose, and the code agrees:

> *"Staged Backtest Runner for Roo Cloud / CI environments. Breaks the Operator 1
> pipeline into 3 independent stages that can be run sequentially across separate
> process invocations, avoiding timeout limits in constrained environments."*

| Surface | Measured |
|---|---|
| Size | 3,242 lines |
| Stages | `run_stage1` (72-472), `run_stage2` (1909-1952), `run_stage3` (1955-2355) |
| Checkpointing | per-sub-stage state on disk via `operator1/stages/runner.py:244-275` |
| Validation | `validate_predictions` (2805-3001) — fetches actuals with `yfinance` (`:2820`), computes `pct_error` / `in_bounds`, writes a comparison |
| CLI | `--market`, `--company`, `--years`, `--stage`, `--run-dir`, `--validate`, `--verbose` |
| Driven by | `run_backtest_staged.py` (559 lines) spawns it per sub-stage (`:194-202`) |

So it is **an execution harness**, not a research backtester. Its value is
surviving timeouts and resuming from a checkpoint. It additionally carries the
only *outcome* check in the tree.

That distinction decides everything below: Qlib's testing ideas should be added
**beside** it, because Qlib's testing model answers a different question.

---

## PART 1 — What Qlib's testing model actually is **[V]**

Read at source this session:

| Qlib module | Mechanism | What it answers |
|---|---|---|
| `qlib/data/dataset/__init__.py` | `DatasetH` with named `segments` = `{"train": …, "valid": …, "test": …}`; `prepare(segments, col_set, data_key)` | "which data may this step see?" |
| `qlib/data/dataset/handler.py` | `DataHandlerLP` with `raw`/`infer`/`learn` keys and separate processor lists per key | "is this transform fit on train only?" |
| `qlib/workflow/task/gen.py` | **`RollingGen`** + `TimeAdjuster`: expands or slides `step` days, yields a *list of task dicts*, `trunc_segments` cuts every non-test window at `test_start` to avoid leakage | "give me the honest sequence of walk-forward evaluations" |
| `qlib/workflow/recorder.py` | `Recorder` with `RUNNING`/`FINISHED`/`FAILED`, params/metrics/artifacts, and it logs `git diff`/`git status` uncommitted code at run start | "which run produced this number, and from what code?" |
| `qlib/model/base.py` | `Model.predict(dataset, segment="test")` — prediction names its segment | "which window was this prediction made from?" |

**The key idea we have not taken is `RollingGen`.** Not the class — the concept
that a walk-forward is a *generated list of segments* rather than a loop with
implicit indices.

---

## PART 2 — What we already have, so the plan builds on it **[V]**

| We have | Evidence | Gap vs Qlib |
|---|---|---|
| `Segments` with `train_slice()` enforcing PIT by construction | `models/walk_forward.py:367-400`; docstring cites Qlib's triple and states the expanding-loop difference | no **generation**: the loop walks indices, nothing enumerates the segment list |
| `run_walk_forward(daily_cache, …, segments=…)` | `walk_forward.py:423-431` | takes one window set per call; a rolling sweep means calling it repeatedly with hand-made windows |
| `--validate` producing `pct_error` / `in_bounds` | `backtest_runner.py:2805-3001` | fetches actuals ad hoc; nothing guarantees the *fitted* window excludes the scored one |
| `timed()` | `logging_setup.py:148` | not used by the stage runner |
| provenance (commit/dirty/diff hash) | `monitoring/provenance.py` + tests | not grouped per run; no status/id |

So: the PIT half is already Qlib-grade. The **generation** half and the **run
grouping** half are missing.

---

## PART 3 — What to add: four items, each independently revertible

### Item R1 — `SegmentPlan`: a declarative rolling generator (from `RollingGen`)

**New module `operator1/models/segment_plan.py`** — a *generator* of named
windows, not a replacement for `run_walk_forward`.

```python
class SegmentPlan(ABC):
    """Enumerate the (train, test) windows a walk-forward evaluation will use."""

    @abstractmethod
    def windows(self, dates: pd.DatetimeIndex) -> list[Window]: ...


class ExpandingPlan(SegmentPlan):
    """Train from fixed start, test a fixed-size block, slide the test forward.

    Mirrors Qlib's RollingGen ROLL_EX: the train window grows, the test window
    slides. `trunc` is applied to the train side so a window can never include a
    day after its test start -- the leakage rule Qlib's trunc_segments exists for.
    """


class SlidingPlan(SegmentPlan):
    """Fixed-size train block that slides (Qlib's ROLL_SD)."""
```

**[D] Why an interface with two concrete plans and not a config flag:** the two
rolling types differ in *which side grows*, and Qlib models exactly this with two
nameable strategies (`ROLL_EX`, `ROLL_SD`). A boolean flag would make the
difference invisible at the call site, which is the convention-coupling problem
this refactor exists to reduce.

**[D] Why not port `RollingGen` itself:** it generates *task dicts* for Qlib's
`qrun`, with `dataset`/`model`/`record` string keys. We have neither. The
transferable part is "enumerate windows, truncate for leakage", not the dict
schema.

**Leakage gate (mandatory, this is the whole point):** for every generated
window, `assert window.train_end < window.test_start`. A test enumerates a plan
over a fixture index and asserts it for all windows — the same invariant
`Segments.train_slice` already enforces for one window, now enforced for the
generated set.

### Item R2 — `--walk-forward` on the existing CLI (additive, not replacing)

**Correction to this plan's first draft.** It proposed `--walk-forward N` without
noting that the CLI already pins a single window with
`--end-date` (default `2024-12-31`) and `--years`. Those two *are* the rolling
axis, so the flag must be defined in terms of them rather than beside them:

```
--walk-forward N        run N rolling test windows, stepping back from --end-date
--wf-step DAYS          days between window starts (default: the test window size)
```

Semantics **[D]**:

- window *k* has `test_end = --end-date - (N-1-k) * wf-step` and
  `test_start = test_end - (test window length)`, so the **last** window ends at
  exactly `--end-date` — the run the user already knows;
- `--years` keeps its meaning: the train lookback for each window;
- with `--walk-forward` absent, `--end-date`/`--years` behave exactly as today.

That last point is the non-destruction guarantee: **absent flag = byte-identical
output**, which is the same opt-in pattern this session used for
`ensemble_weights`, and it is provable rather than asserted.

**Interaction with `--stage`** **[V]**: `--stage` accepts top-level stages (1/2/3),
*sub-stage ids* (`3.1`, `4.1`, `7.5`) and *ranges* (`3-6`, `2a`), and defaults to
`all`. So the rule is not "reject unless all": a sweep over sub-stages is
meaningful for cheap stages and meaningless for others. Decision **[D]**: allow
`--walk-forward` only with a **top-level** stage or `all`, and refuse it for a
sub-stage id with a message naming why (a window × sub-stage matrix is almost
never what a user means, and it multiplies the `yfinance` fetches of R5).

**[D] Why on this file and not a new script:** `run_backtest_staged.py` spawns
`backtest_runner.py` per sub-stage, so a new entry point would silently not be
reachable from the staged path. One flag keeps a single entry surface — which is
the lesson already recorded in `HOW-TO-RUN.md`'s "one documented entry-point
table".

### Item R3 — `RunRecorder` (from `qlib/workflow/recorder.py`)

Already specified in `plans/qlib-structure-round3-plan.md` PART 3. It belongs to
this plan too because a rolling sweep *without* run grouping produces N
unlabelled directories. Qlib's specific behaviours worth copying:

- **status lifecycle**: `SCHEDULED → RUNNING → FINISHED|FAILED`, so a crashed
  window is distinguishable from one that never started;
- **code captured at start**: it runs `git diff` / `git status` and stores them —
  we already collect this shape in `provenance.py`, so the recorder should
  *reuse* it, not re-collect it **[D]**;
- **artifacts by name**: `log_artifact(path, artifact_path=…)` so a window's
  profile and ledger are addressable.

### Item R4 — `timed()` on the sub-stage dispatch

`operator1/stages/runner.py` dispatches 46 sub-stages and does not time them
individually; `logging_setup.timed` exists unused for this. Wrap the dispatch and
append a row to `cache/model_runs.jsonl` (the JSONL module consolidated this
session already provides the writer). This answers "which sub-stage dominates a
window" without changing any stage logic.

---

## PART 4 — What should NOT be replaced, and why **[V]**

| Qlib has | We keep ours because |
|---|---|
| `Recorder` **on mlflow** | mlflow is a heavy dependency for "one directory per run". Qlib wraps it for a UI we do not have. We take the *lifecycle*, not the backend. |
| `qrun` / YAML task configs / `init_instance_by_config` | ours is a Python function graph. String→class resolution silently picks the wrong class after a refactor — already rejected in `registry.py` and in `qlib-structure-adoption-full-plan.md`. |
| `backtest/` (account, position, executor, exchange) | Qlib simulates **orders**. Operator 1 emits a signal per company and never places one. There is nothing to fill and no portfolio to mark. Re-litigating this wastes effort. |
| `DatasetH` replacing `PipelineState` | **Different concerns, so no** — but this row's first draft was wrong and the correction matters. It claimed `PipelineState` "carries ~93 fields of accumulated results". Measured: `PipelineState` has **6 `__init__` parameters and 12 `self.x` assignments**, and it is a plain class, not a dataclass. It is a *run handle*, not a data container: it holds the cache path, `linked_caches`, `linked_agg_df` and four config values, and **re-reads parquet in `__init__`**. `DatasetH` is a data provider; they are not substitutes. **The real gap the wrong number hid:** a handle that re-reads parquet on construction is exactly the pattern `DataHandler` centralises, and that is a smaller, well-defined change than "replace PipelineState". Recorded as a candidate (see PART 9), not as a rejection. |
| `RollingGen` exactly | it emits Qlib task dicts; we need windows. |

**And one thing of ours that must not be replaced by Qlib's model:** the
timeout-surviving staged execution. Qlib has no equivalent, because it runs in
one process against a data server. `backtest_runner.py` exists for that reason
and stays.

---

## PART 5 — Ripple analysis

### 1. `run_backtest_staged.py` (559 lines) **[V]**
Spawns `backtest_runner.py` with `--stage <id>` and streams output (`:194-202`).
Adding `--walk-forward` does not affect it; the new flag must therefore be
**ignored safely** when the staged driver runs single stages. Decision: the flag
is rejected with a clear message when combined with `--stage` unless the stage is
`all` [D] — silently composing them would produce a window × sub-stage matrix
nobody asked for.

### 2. Checkpoint compatibility **[V]**
`runner.py:244-275` loads `state.load_checkpoint(prev)`. A walk-forward run writes
separate directories per window, so existing single-run checkpoints keep loading.
**Gate:** a test loads a pre-existing checkpoint file and asserts the stage
resumes — the round-trip must be proven, not assumed.

### 3. Profile / ledger paths **[V]**
`prediction_ledger` writes beside the ledger (`score_runs.write_report` uses
`Path(path).parent`), so per-window directories work without change. The
dashboard's Accuracy page reads `cache/prediction_metrics.json` — a sweep must
**not** overwrite it per window; each window's metrics live in its own directory
and an aggregate is written once at the end [D].

### 4. Second pass — what the first pass missed
- **`--validate` uses `yfinance`** (`:2820`). A 10-window sweep means 10 network
  fetches; a single fetch covering the full span should be hoisted and sliced per
  window [D], both for speed and to stop a flaky endpoint failing one window.
- **`Segments.valid` is read only for a log line.** Measured precisely: it
  appears at `:390` (declaration), `:410-415` (inside `describe()`, formatting a
  string), and nowhere in the loop — `run_walk_forward` uses only
  `segments.min_history` (`:497`) and `segments.train_slice` (`:527`). So it is
  the `n_real_obs` pattern in miniature: a declared field that affects a message
  but not a computation. R1's `Window` should carry `valid` so it finally has a
  behavioural consumer, or the field should go.
- **Ten windows × 46 sub-stages = 460 timings.** Without R4 this is unreadable;
  with it, one query.

### 5. Third pass — still missing
- **No aggregate scorer.** N per-window metric files need one summariser:
  median MAE, coverage spread, worst window. That is *new reporting*, not Qlib —
  flagged so it is not assumed away.
- **`consolidate_app.py`** exists as a 6th entry point and is untouched here.

---

## PART 6 — Execution order

| # | Step | Gate |
|---|---|---|
| 1 | `segment_plan.py` (`SegmentPlan`, `ExpandingPlan`, `SlidingPlan`, `Window`) | leakage test: `train_end < test_start` for every generated window |
| 2 | `run_walk_forward` accepts a `Window`; `valid` honoured or removed | existing walk-forward tests unchanged when no plan is passed |
| 3 | `RunRecorder` + `JsonlRunRecorder` (shared with round-3 PART 3) | manifest round-trip; status transitions |
| 4 | `--walk-forward N` on the CLI, opt-in | with the flag absent, a run is byte-identical to today |
| 5 | hoist the `yfinance` fetch for a sweep | one fetch serves all windows; a network failure fails the run once, visibly |
| 6 | `timed()` on sub-stage dispatch | `model_runs.jsonl` gains one row per sub-stage |
| 7 | aggregate report across windows | one file with median/spread/worst, beside the per-window dirs |

Steps 1-2 are pure additions (no call site changes). Step 4 is the only CLI
change and is opt-in. Step 5 touches network behaviour and is separately
revertible.

---

## PART 7 — Verification

```bash
# ruff, both commands
ruff check . && ruff format --check .

# the leakage invariant, over a generated set rather than one window
.venv/bin/python -m pytest tests/test_segment_plan.py -q

# opt-in means opt-out is identical
.venv/bin/python -m pytest tests/test_backtest_runner_cli.py -q

# unchanged single-run behaviour
.venv/bin/python -m pytest tests/test_survival_timeline_walkforward.py -q

# full suite -> GitHub CI, not this laptop
gh workflow run tests.yml
```

Acceptance criteria:

1. Every generated window satisfies `train_end < test_start` — enumerated, not
   sampled.
2. With `--walk-forward` absent, `backtest_runner.py` produces byte-identical
   output to the current version on the same input.
3. A pre-existing checkpoint still loads and resumes.
4. A sweep writes one directory per window and exactly one aggregate file; the
   dashboard's `cache/prediction_metrics.json` is untouched until the aggregate.
5. `run_backtest_staged.py --stage <id>` behaves exactly as today.

---

## PART 8 — What makes this solid rather than a rewrite

1. **The file's purpose is stated from its own docstring and confirmed by code**,
   not guessed from its name.
2. **Qlib's model is described as five separate mechanisms**, and each is either
   taken, adapted, or rejected with a reason. "Adopt Qlib's testing" is not a
   plan; "take `RollingGen`'s window generation and leave its task dicts" is.
3. **The strongest part of what we have — PIT-enforcing `Segments` — is kept**,
   and the new generator is built to feed it.
4. **The one thing Qlib cannot give us is named**: timeout-surviving staged
   execution stays.
5. **Opt-in, byte-identical default** for every behavioural change, which is how
   this session's earlier work was validated.
6. **A declared-but-unread field (`Segments.valid`) is called out** — fixing or
   removing it is part of the work, not left as another `n_real_obs`.

---

## PART 9 — Rethink log (what checking changed)

Two claims in this plan's first draft were wrong, and both were caught by
measuring rather than rereading:

1. **"`Segments.valid` is unread."** It *is* read — by `describe()` at
   `:410-415` — but only to format a log line; the loop never consults it. The
   conclusion survived in a sharper form: it is a declared field with no
   behavioural consumer, which is the `n_real_obs` pattern in miniature.
2. **"`--walk-forward N` is a new axis."** It is not: the CLI already pins one
   window with `--end-date` + `--years`. The flag must be defined *from* those,
   with the last window ending exactly at `--end-date`, or it would silently mean
   something different from what the user already gets when omitting it.


---

## PART 9 — Rejection audit: why each "no" was a "no"

The user asked the right question — *are these rejected because the work is
large?* — and the repo has form on this: `qlib-structure-adoption-full-plan.md`
opens by admitting prior rejections were *"partly effort-avoidance."* So each
rejection is re-classified by its **real** reason, not by cost.

| Rejected | Outlets that would change **[V]** | Real reason | Class |
|---|---|---|---|
| `init_instance_by_config` (string→class) | **1** consumer (`model_probe.py`, 27 `MODELS.register` calls, 2 importers) | `operator1/registry.py` **already is** Qlib's Registry, deliberately callable-based; the alternative is documented and correct | **Mechanism differs** — permanent |
| `backtest/` (orders/portfolio) | **0** | we emit a signal and never place an order; nothing to fill | **No such case** — permanent |
| `RollingGen` verbatim | n/a | it emits `qrun` task dicts; we have no such schema | **Mechanism differs** — permanent |
| `DatasetH` *replacing* `PipelineState` | 8 stage modules | they are different concerns (handle vs data provider) — **but** this row was first justified with a fabricated "~93 fields" | **Wrong reason given** — corrected above |
| `TrainerRM` / task pool | 2 (`joblib.Parallel` already in `forecasting.py:3417,3752`) | was "one company, one box" | **Deferred, not decided** |

### The two honest corrections

1. **`PipelineState` is not what the old number said.** 6 `__init__` params, 12
   `self.x` assignments, plain class. The "93 fields" figure came from
   `fix-plan-debug-scan-issues-5-bugs-...md:3` — an old *scan description*, not
   from the code — and I repeated it. The conclusion (no swap) survives; the
   reason had to be replaced.

2. **`TrainerRM` should be reopened when the case arrives.** A walk-forward sweep
   is N runs, which is precisely the shape a task pool fits. It stays rejected
   only until R2 lands; after that, "one company" is no longer the whole story.

### Newly surfaced candidate (what the wrong number was hiding)

`PipelineState.__init__` re-reads parquet (`self.cache = pd.read_parquet(...)`,
`self.linked_agg_df = pd.read_parquet(...)`). A run handle that performs I/O on
construction is the pattern `DataHandler` centralises, and it is why a resume
path can be slow or can silently pick up a stale file.

**Candidate C1 — `PipelineState` becomes a handle over a `CacheSource`**: an
object that owns the parquet path and exposes `load()` behind the existing
attribute access (`state.cache`), so the I/O point is one place and testable.
Smaller than "replace PipelineState", and it does not touch the 8 stages'
attribute use. Not scheduled here; recorded so the next plan does not mistake a
handle for a container again.
