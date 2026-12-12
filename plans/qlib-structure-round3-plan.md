# Plan: Qlib structure round 3 — contracts for the compute layer

*2026-12-12. Status: PLAN — not implemented. **[V]** = verified this session with
the measurement shown; **[D]** = design decision with its reason.*

Permission granted for heavy rewrites and ABCs. This plan uses them — but only
where a measured count justifies the churn, and every rewrite is gated on
behavioural equivalence.

**Scope discipline:** no computing model's *mathematics* changes. `forecasting`,
`monte_carlo`, `prediction_aggregator`, `conformal`, `copula`, `sensitivity`,
`financial_health`, the translator and the LLMs keep their algorithms. What
changes is the *shape* they are reached through.

---

## PART 0 — What Qlib has that we still do not, measured

| # | Finding | Measurement **[V]** | Qlib answer |
|---|---|---|---|
| **S1** | **21 `compute_*` functions in 17 feature modules share no contract.** They disagree on the second argument (`macro_data`, `state`, `freq`, `segment_data`) **and on the return shape** — three different kinds | `grep '^def compute_'` → 21 functions; 11 take a non-uniform extra argument. Return shapes: `DataFrame` (`compute_behavioral_signals`), `(DataFrame, Result)` (`compute_macro_quadrant:148` → `return cache, result` at `:253`), and bare `None` on an empty input in **8 modules** (`options_signals` alone has 19 `return None` sites) | `Processor.apply(df) -> df` |
| **S2** | **`predict()` exists in 7 model modules with no base class** | 7 files define `def predict`; zero shared ABC in `operator1/models/` | `BaseModel.predict`, `__call__` sugar |
| **S3** | **Every run is state, never an experiment** | `provenance.py` records code state only; no run registry | `Recorder` |
| **S4** | **`timed()` exists but is barely used** | `logging_setup.timed` at `:148`; the stage runner and the 21 compute functions do not use it | `TimeInspector.logt` |

**Correction to an earlier draft of this plan.** That draft claimed S5, that
`merge_statements` fsyncs its parent directory at `cache_handler.py:3003`.
**Checking disproved it**: `grep 'O_DIRECTORY\|os.fsync' operator1/steps/cache_handler.py`
returns **nothing**. The only parent-directory fsync in the tree is in
`monitoring/kaggle_push_guard.py`. S5 is therefore **withdrawn**, and PART 5 is
gone — there is no stronger guarantee to merge, because `cache_handler` does not
persist atomically at all. Recorded rather than quietly deleted, because a plan
that invents a fact is worse than one that is short.

---

## PART 1 — S1: a `Processor` protocol for the compute layer

### 1.1 Why an ABC is justified here **[D]**

The measured heterogeneity is the argument: 21 functions, 11 with a second
argument whose meaning differs per module, no declared readonly or
inference-safety property. A caller cannot know, from a signature, whether
`compute_x` mutates the frame it is given. That is the same class of defect as
the `return_5d` read: a convention everyone believes and nothing checks.

Qlib's `Processor` is deliberately **narrow** (`apply`, `is_for_infer`,
`readonly`). We copy the shape, not the code.

### 1.2 The contract

New module **`operator1/features/processor.py`**:

```python
class Processor(Protocol):
    """A named, declarative step that turns one cache frame into another.

    Mirrors Qlib's Processor: an object with a name, a transforming call, and
    two *declared* properties a caller can rely on without reading the body.
    """

    name: str

    def apply(self, cache: pd.DataFrame) -> pd.DataFrame:
        """Return the transformed frame. Must not mutate the input."""

    def readonly(self) -> bool:
        """True when apply() never writes to its input."""

    def is_for_infer(self) -> bool:
        """False when this step may only run inside the training window."""
```

**[D] Protocol, not ABC, for adoption.** A Protocol lets the 21 existing
functions satisfy it via thin adapters *without editing them*, so adoption can be
incremental and each step revertible. Qlib uses `abc.ABC` because it controls all
subclasses; we are retrofitting, and a Protocol is the non-breaking form.

**[D] One ABC is introduced anyway, for new code:**
`BaseStep(ABC)` with the same three members, so a newly written step must
implement them. Existing functions are wrapped as `FnStep(fn, name, readonly=...)`.
Both satisfy `Processor`, so call sites type against the Protocol.

### 1.3 Adapter, and the migration ladder

**The adapter must handle all three measured return shapes** **[V]**:

| Shape | Example | Adapter behaviour |
|---|---|---|
| `DataFrame` | `compute_behavioral_signals` | return it |
| `tuple[DataFrame, Result]` | `compute_macro_quadrant:253` → `return cache, result` | unpack: return the frame, **hand the result to a sink** so the caller still gets it |
| `None` | 8 modules, on an empty/absent input | return the frame unchanged — this is a legitimate "nothing to do", not a failure |

**[D] The `Result` sink is the important design point.** Qlib's `Processor`
returns one object because Qlib's processors produce no side results. Ours do:
`MacroQuadrantResult`, `SegmentResult` and friends are consumed downstream. So
`FnStep` takes an optional `on_result: Callable[[Any], None]`, and `run_steps`
collects results into a dict keyed by step name. Without that, adopting the
protocol would silently *drop* half of what these functions produce.

```python
@dataclass
class FnStep:
    """Adapt an existing ``compute_*(cache, …) -> frame | (frame, result) | None``."""

    fn: Callable[..., Any]
    name: str
    readonly: bool = False  # measured, see 1.4
    is_infer_safe: bool = True
    on_result: Callable[[Any], None] | None = None

    def apply(self, cache: pd.DataFrame) -> pd.DataFrame:
        out = self.fn(cache)
        if out is None:  # legitimate no-op
            return cache
        if isinstance(out, tuple):  # frame + side result
            frame, result = out[0], out[1]
            if self.on_result is not None:
                self.on_result(result)
            return frame
        return out
```

Note this is a **plain class, not frozen** — `on_result` is a callback and the
step is used imperatively; freezing it bought nothing and made the sink awkward.

**The ladder, one commit per rung:**

| Rung | Change | Gate |
|---|---|---|
| 1 | Add `processor.py` (`Processor` Protocol, `BaseStep` ABC, `FnStep`). Nothing imports it. | imports; adapter tests for all three shapes |
| 2 | `FEATURE_STEPS` registry with `readonly` **measured per function** (1.4) | registry names == `grep '^def compute_'` |
| 3 | `run_steps(cache, steps) -> (frame, results)` | output identical to the current sequential calls on a fixture; `results` carries the same objects `main.py` gets today |
| 4 | Convert call sites in `main.py` / `backtest_runner.py`, one group at a time | each group's profile output unchanged |

**[D] Why not rewrite the 21 signatures directly:** each is called from
`main.py` and `backtest_runner.py` with different extra arguments; changing the
signature couples this work to the parity problem (merge-list Tier 3). The
registry + adapter gives the structural benefit — a declarative, ordered,
introspectable pipeline — without that coupling.

### 1.4 `readonly` must be measured, not guessed **[D]**

A wrong `readonly=True` silently drops a mutation (the adapter would pass a copy
and throw the result away). So rung 2 records, per function, whether it mutates:
a fixture frame is deep-copied before the call and compared after; a change means
`readonly=False`. The measurement is a test, so it cannot rot.

---

## PART 2 — S2: `BaseModel` for the model layer

### 2.1 The contract

New module **`operator1/models/base.py`**:

```python
class BaseModel(ABC):
    """A model that can be asked for a forecast and reports its own name."""

    name: str

    @abstractmethod
    def predict(self, *args: Any, **kwargs: Any) -> Any: ...

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return self.predict(*args, **kwargs)
```

**[D] No `fit(dataset, reweighter)`.** Qlib's `Model.fit` takes its `Dataset` +
`Reweighter`; our `fit_*` functions take a `np.ndarray` plus a `n_forecast` int
and return `(array, ModelMetrics)`. Copying the signature would be copying a
shape our data layer does not have — the mistake `qlib-structure-adoption-full-plan.md`
already recorded for `init_instance_by_config`.

### 2.2 What is worth taking

1. **`__call__` sugar** — `model(x)` instead of `model.predict(x)`, so call sites
   stop caring which is implemented.
2. **`name` as a required attribute** — kills the
   `model_name="gradient_boosting"`-after-a-fallback ambiguity that cost the
   probe three debugging rounds (`used_fallback` heuristics).
3. **`is_fitted` as a declared property**, replacing the `fitted: bool` field
   scattered across `ModelMetrics` and the wrappers, where a missing setter
   means "false" and reads as "the model failed".

**Adoption:** the 7 modules with `predict` get a `BaseModel` subclass wrapper
only where they already expose an object (the `*Wrapper` classes in
`forecasting.py:3856-4889` already are objects — they get `BaseModel` as a base
directly, which is a **real** change and the reason this item is worth doing).
Function-style models (`fit_*`) stay functions and are adapted, not rewritten.

---

## PART 3 — S3: a run recorder

### 3.1 What we have **[V]** vs what Qlib has

`monitoring/provenance.py` captures *code* state (commit, branch, dirty flag,
diff hash, redacted argv) — verified in its tests. It does not capture **what
happened in the run**: no run id grouping, no status, no params, no artifacts,
no way to answer "show me run X's metrics and ledger rows together".

### 3.2 The contract, deliberately small

New module **`operator1/run_recorder.py`**:

```python
class RunRecorder(ABC):
    """Group everything one pipeline run produced under one id."""

    STATUS_RUNNING = "RUNNING"
    STATUS_FINISHED = "FINISHED"
    STATUS_FAILED = "FAILED"

    @abstractmethod
    def log_params(self, **kwargs: Any) -> None: ...
    @abstractmethod
    def log_metrics(self, step: int | None = None, **kwargs: Any) -> None: ...
    @abstractmethod
    def log_artifact(self, path: Path | str, artifact_path: str | None = None) -> None: ...
    @abstractmethod
    def end_run(self, status: str) -> None: ...
```

**One concrete implementation, no MLflow:** `JsonlRunRecorder`, writing
`cache/runs/<run_id>/{params,metrics}.jsonl` plus a `manifest.json`, built on
`operator1.jsonl_log` (the module this session already consolidated). **[D]**
mlflow is a heavy dependency for what is one directory per run; Qlib wraps it
because it offers a UI, which we do not need.

**[D] Why ABC and not Protocol here:** this is *new* code with a small, closed
set of implementations (local JSONL now, maybe a remote sink later). An ABC
enforces the contract on anything new; a Protocol would let a half-implemented
recorder pass silently.

### 3.3 Wiring, minimal and reversible

`main.py` and `backtest_runner.py` open a recorder at the run's start and close
it in a `finally`, tagging the existing artifacts (profile, ledger rows,
`model_runs.jsonl`) with the `run_id` that `prediction_ledger` already writes
(`run_id=f"{market}:{ticker}:{as_of}"`). **[V]** that field already exists, so
the recorder mostly *indexes* what is already there.

---

## PART 4 — S4: use the `timed()` we already have

`logging_setup.timed` exists (`:148`) and is under-used. **[D]** Wrap the 46
sub-stages and the 21 feature steps in it so `cache/model_runs.jsonl` (which
already records `seconds`) gains stage rows, answering "which stage is slow"
without reading log prose. There is a model for this already in the repo: the
`model_probe` clock.

---

## PART 5 — Ripple analysis

### R1. Tests that pin current shapes **[V]**

- `tests/test_phase3_features.py` calls `compute_*` directly → adapters keep the
  functions callable, so these pass untouched.
- `tests/test_model_probe.py` relies on `model_name` behaviour → `BaseModel.name`
  must be *the same string* the probe expects; the wrapper change is gated on
  that file passing.
- `tests/test_cache_handler_contract.py` pins `merge_statements` behaviour → the
  fsync addition must not change written bytes, only durability.

### R2. Pickle/checkpoint compatibility **[D]**

`PipelineState` pickles result dataclasses. Adding a base class does not change
dataclass field order, so checkpoints stay loadable — but this must be *tested*
with the existing round-trip test, not assumed.

### R3. Second pass — what the first missed

- **`run_steps` ordering is semantic**, not cosmetic: `derived_variables` must
  precede the modules that read its columns. The registry must therefore carry
  an explicit order *and* a test that the order matches the current call sequence
  in `main.py`, or the "structure" becomes a source of new bugs.
- **`FnStep.apply` must not silently swallow `None`.** If a `compute_*` returns
  `None` (some do, writing into `cache`), returning `cache` unaugmented is the
  right behaviour *only* when `readonly=False`; otherwise it hides a bug. The
  adapter raises when `readonly=True` and the result is `None`.
- **`RunRecorder` must not become a second source of truth for `run_id`.**
  `prediction_ledger` already defines it; the recorder reads it, never mints it.

### R4. Third pass — what is still out of scope

- Rewriting `main.py`/`backtest_runner.py` into shared stage modules (Tier 3 of
  the merge list) — a prerequisite for full benefit, but a separate plan.
- `init_instance_by_config`, Qlib's backtest/portfolio layer, `TrainerRM`.
- Any change to a model's mathematics.

---

## PART 6 — Execution order

| # | Step | Gate |
|---|---|---|
| 1 | `features/processor.py` (Protocol, `BaseStep`, `FnStep`) + tests | imports; adapter tests |
| 2 | `FEATURE_STEPS` registry with measured `readonly` | registry names == `grep '^def compute_'`; mutation measurement test |
| 3 | `run_steps` + order test | output identical on a fixture |
| 4 | `models/base.py` + `BaseModel` on the 7 wrapper classes | `test_model_probe.py` green; `name` unchanged |
| 5 | `run_recorder.py` (ABC + `JsonlRunRecorder`) | manifest round-trip; ledger `run_id` correlation |
| 6 | Wire recorder into `main.py` / `backtest_runner.py` | profile + ledger carry the same `run_id` |
| 7 | `timed()` on sub-stages and feature steps | `model_runs.jsonl` gains stage rows |

Steps 1-3 give the structure benefit with the least risk; 4 is the one that
changes existing classes; 5-6 are new surface; 7 is independent.

---

## PART 7 — Verification

```bash
ruff check . && ruff format --check .

# the registry must not drift from reality
.venv/bin/python -c "
import subprocess, re
from operator1.features.processor import FEATURE_STEPS
src = subprocess.run(['grep','-rh','^def compute_','operator1/features/'],
                     capture_output=True, text=True).stdout
actual = {re.match(r'def (\w+)', l).group(1) for l in src.splitlines()}
assert set(FEATURE_STEPS) == actual, set(FEATURE_STEPS) ^ actual
print('registry matches all 21 compute_* functions')"

# order must match main.py's current sequence
.venv/bin/python -m pytest tests/test_feature_step_order.py -q

# model contract
.venv/bin/python -m pytest tests/test_model_probe.py -q

# then the full suite -> GitHub CI, not this laptop
```

---

## PART 8 — What makes this "solid" rather than churn

1. **Measured justification per item.** 21 functions and 7 `predict`s are counts,
   not impressions.
2. **Protocol for adoption, ABC for new code.** The distinction is stated because
   it determines whether the change is revertible.
3. **`readonly` is measured, not declared by hope** — a wrong `True` silently
   discards a mutation.
4. **Registry equality is a test**, so the moment a new `compute_*` appears
   without registration, CI says so. That is the `return_5d` class of defect
   closed structurally.
5. **Ordering is explicit and tested**, because order *is* semantics here.
6. **No model mathematics changes**, and the one place a base class really
   applies (`*Wrapper`) is called out as the actual rewrite.
7. **Everything is gated on behaviour-identical output**, then on CI.

---

## PART 9 — Rung 3 measured: bounded ripple, and an unenforced divergence

Before touching a call site, the cost was measured. Two numbers and one finding.

### The ripple is bounded **[V]**

| Entry point | Call sites | Distinct registered steps |
|---|---|---|
| `main.py` | **18** (`derived_variables` twice — once per entity) | 17 |
| `backtest_runner.py` | **17** | 17 |

**35 call sites total**, one line each. That is a tractable refactor, not a
rewrite — and it is much smaller than the "6 results used 5-13 times each"
figure suggested, because those uses are *reads of a stored result*, not
additional call sites.

### The finding: the two paths apply the same 17 steps in a different order **[V]**

Extracted by AST (first appearance per name), the orders are **identical except
at positions 9-10**:

| Position | `main.py` | `backtest_runner.py` |
|---|---|---|
| 9 | `compute_peer_ranking` | `compute_news_sentiment` |
| 10 | `compute_news_sentiment` | `compute_peer_ranking` |

Same 17 steps, same set, **two of them swapped**. Nothing declared either order,
nothing tests either order, and nothing noticed.

### Is the swap harmful today? **No — verified, not assumed** **[V]**

The question that decides severity is whether either step consumes the other's
output. Measured by column-literal analysis:

```
peer_ranking  writes 3   reads 3
news_sentiment writes 12  reads 18
news_sentiment reads what peer_ranking writes: NONE
peer_ranking  reads what news_sentiment writes: NONE
```

The write-sets are disjoint from the read-sets in both directions
(`peer_rank_composite`/`peer_rank_label`/`is_missing_peer_rank` vs
`sentiment_score`/`sentiment_*`/`policy_risk_*`). So the swap changes nothing
today.

### Why it still matters **[D]**

This is a **latent** defect, not a live one, and the distinction is the honest
one to make. But it is precisely the class the repo keeps paying for:

- `fix-guide-extract-stage-1-into-shared-sub-stages...md` records **13 separate
  parity-fix commits** for `backtest_runner.py`;
- the failure mode is always the same shape — one path is edited, the other is
  not, and the divergence is silent because nothing compares them;
- here the divergence **already exists** in the declared sequence, before any of
  this refactoring. The two files disagree about the order of two steps and no
  mechanism can tell you that.

A single `MAIN_PIPELINE_ORDER`-style sequence consumed by both paths closes it:
the order becomes one declaration with a test, instead of two incidental orders
that happen to agree except where they do not.

### What rung 3 would therefore be **[D]**

Not "adopt `run_steps` at the call sites" — that would *create* a divergence
risk while removing one. The valuable step is narrower:

1. make the sequence **shared and tested** (done: `MAIN_PIPELINE_ORDER`);
2. have both entry points consume **the same declaration** for the steps that
   need no extra input, with the 6 result-returning steps handled by the
   `on_result` sink;
3. gate on **byte-identical output** from both paths, and on a test that the two
   paths' effective orders are now equal *by construction* rather than by
   coincidence.

Step 3's second half is the real deliverable: today "the orders agree" is an
observation; after it, it is an invariant.
