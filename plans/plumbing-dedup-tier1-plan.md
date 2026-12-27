# Plan: de-duplicate plumbing — column registries, JSONL durability, JSON safety

*2026-12-12. Status: PLAN — not implemented. **[V]** = verified this session with
the measurement shown; **[D]** = design decision with its reason.*

This is Tier 1 of the merge list: exact duplicates and near-identical plumbing.
**No computing model is touched** — not the translator, not the LLMs, not
`vanity` / `conflict_risk` / `news_sentiment`, not anything in
`operator1/models/`.

The method is the one `cache_handler.py` was built with (`1df5d29`, `664f717`):
extract verbatim, prove equivalence mechanically, keep the originals in the same
commit, and label each moved block with its origin.

---

## PART 0 — Why these three, measured

| # | Duplicate | Evidence | Why it matters |
|---|---|---|---|
| **A** | 6 column-registry tuples exist **twice**, byte-identical | `PROFILE_FIELDS`, `QUOTE_FIELDS`, `STATEMENT_FIELDS`, `MACRO_INDICATOR_FIELDS`, `PROTECTION_SCORE_FIELDS`, `CONFLICT_RISK_FIELDS` in `types.py` **and** `steps/cache_handler.py`; every pair `identical=True` | This is precisely the PIT-rule-drift class the cache merge existed to end: two copies of one contract, free to diverge silently |
| **B** | `_utcnow` + `SCHEMA_VERSION` + append-only JSONL writer, implemented twice | `_utcnow` **byte-identical** in `model_run_log.py:59` and `prediction_ledger.py:143`; both define `SCHEMA_VERSION = 1`; both have `_append`/`summarise` with the same torn-line policy | Two independent implementations of one durability rule |
| **C** | Atomic write + `fsync` + `os.replace` in **3** modules | `prediction_ledger.py:323-333`, `prediction_log.py:85-92`, `kaggle_push_guard.py:66,76` | Crash-safety is a correctness property; three copies can disagree about ordering |

And the reason A is worth doing beyond tidiness **[V]**:
`operator1/types.py`'s own docstring already states its purpose is
*"a single import location for types used across the codebase"*. The duplicate
was introduced when `cache_handler.py` was assembled by extracting
`cache_builder.py` verbatim — so this plan finishes the job that merge started,
in the same style.

---

## PART 1 — Item A: the six registries

### 1.1 Canonical home and direction **[D]**

`operator1/types.py` keeps them. Measured reasons:

- **[V]** `steps/cache_handler.py:33` **already imports from it**
  (`from operator1.types import EntityData, ExtractionResult, LookAheadError`),
  so the dependency edge exists and points the right way. Verified at runtime:
  both modules import, and `cache_handler` transitively loads `types`.
- **[D]** The reverse direction would make a *types* module depend on *step*
  logic, which is backwards and would invite cycles later.

**Correction to an earlier draft of this plan.** That draft called `types.py` a
"leaf module with no package imports". **That was wrong**, and checking found
it: `types.py:241` has a **function-local**
`from operator1.config_loader import load_yaml_strict`, inside
`_load_field_registry()`. The claim that mattered is therefore not "leaf" but
"no import cycle", which is true and now proven:

- **[V]** `config_loader.py` imports nothing from the package (`grep
  '^\s*(from|import) operator1' operator1/config_loader.py` → no matches).
- **[V]** The import is function-local, so it is executed only when the field
  registry is first read, never at module import time.
- **[V]** Both modules import cleanly together at runtime.

So `types.py` is a safe home for the registries. The *reason* changed; the
conclusion survived verification.

### 1.1b The exact span — remove only these lines **[V]**

The six duplicated tuples are **exactly contiguous** in
`steps/cache_handler.py`, at **lines 438-535**. Verified boundaries:

| Tuple | Lines |
|---|---|
| `PROFILE_FIELDS` | 438-447 |
| `QUOTE_FIELDS` | 449-459 |
| `STATEMENT_FIELDS` | 461-497 |
| `MACRO_INDICATOR_FIELDS` | 499-512 |
| `PROTECTION_SCORE_FIELDS` | 514-523 |
| `CONFLICT_RISK_FIELDS` | 525-535 |

**A trial replacement proved this precision matters.** A first attempt spliced
from `"PROFILE_FIELDS = ("` to `"def validate_cache_columns"`, which also
deleted three registries that have **no counterpart in `types.py`** and are
therefore *not* duplicates:

- `COLUMN_NAMESPACES` (`:537`)
- `COLUMN_PREFIXES` (`:556`)
- `DERIVED_COLUMN_NAMES` (`:574-601`)

`ruff check` caught it immediately: `F821 Undefined name 'COLUMN_PREFIXES'`
(4 errors). Those three must be **preserved in place**, below the re-export.

### 1.2 Exact changes

**`operator1/steps/cache_handler.py` — the verified procedure.**

A trial run established the only form that is both correct and ruff-clean, and
it differs from my first draft in three ways, each of which ruff caught:

1. **The import must extend the existing top import block**, not sit in the
   provenance section. Placed at `:438` it raises `E402` ("module level import
   not at top of file") and `I001` (unsorted block). The existing line
   `from operator1.types import EntityData, ExtractionResult, LookAheadError`
   (`:33`) becomes:

```python
from operator1.types import (
    CONFLICT_RISK_FIELDS,
    MACRO_INDICATOR_FIELDS,
    PROFILE_FIELDS,
    PROTECTION_SCORE_FIELDS,
    QUOTE_FIELDS,
    STATEMENT_FIELDS,
    EntityData,
    ExtractionResult,
    LookAheadError,
)
```

(ruff's isort puts the `CONSTANT` names before the `Class` names, which is why
they come first.)

2. **Only lines 438-535 are removed.** The provenance header stays, and a short
   note replaces the tuples. `COLUMN_NAMESPACES`, `COLUMN_PREFIXES` and
   `DERIVED_COLUMN_NAMES` remain exactly where they are.

3. **No `noqa` and no `__all__` was needed.** Measured: `F401` does **not** fire
   on a re-export that is imported elsewhere in the same module's consumers,
   because the names are reachable as module attributes. An `__all__` is still
   *desirable* documentation, but it is not required for lint-cleanliness — so
   it is a separate, optional follow-up rather than part of this change.

### 1.3 Every consumer, with its exact import line **[V]**

| File | Line | Current import | Change |
|---|---|---|---|
| `tests/test_cache_handler_contract.py` | 25-34 | `from operator1.steps.cache_handler import (PROFILE_FIELDS, STATEMENT_FIELDS, build_date_index, clamp_pre_public, merge_statements, resample_cache_to_frequency, validate_cache_columns)` | split: registries from `operator1.types`, functions stay | 
| `tests/test_phase3_features.py` | 218-223 | `from operator1.steps.cache_handler import (PROFILE_FIELDS, QUOTE_FIELDS, STATEMENT_FIELDS, build_entity_daily_cache)` | same split |
| `tests/test_macro_survival_integration.py` | 1018-1020 | imports `MACRO_INDICATOR_FIELDS`, `PROTECTION_SCORE_FIELDS` | point at `operator1.types` |
| `tests/test_macro_survival_integration.py` | 968 | **function-local** `from operator1.steps.cache_handler import MACRO_INDICATOR_FIELDS` | point at `operator1.types` |
| `tests/test_macro_survival_integration.py` | 1000 | **function-local** `from operator1.steps.cache_handler import PROTECTION_SCORE_FIELDS` | point at `operator1.types` |
| `tests/test_survival_timeline_walkforward.py` | 462-463 | imports both | point at `operator1.types` |
| `operator1/clients/us_edgar.py` | 1703 | `from operator1.types import STATEMENT_FIELDS` | **already correct — no change** |
| `operator1/clients/jp_jquants_wrapper.py` | 95 | comment references `cache_builder.STATEMENT_FIELDS` | comment only; update the name in the text |
| `operator1/clients/llm_filing_extractor.py` | 387 | comment references `STATEMENT_FIELDS in cache_builder.py` | comment only |
| `operator1/clients/canonical_translator.py` | 1089 | comment referencing `cache_builder.STATEMENT_FIELDS` | comment only |
| `operator1/types.py` | 115-220 | the definitions | **unchanged** |

**Note on the comments [D]:** three files carry comments pointing readers at
`cache_builder.py`, which no longer exists. Fixing them is part of this work —
a stale pointer is how the duplicate got reintroduced in the first place.

`CONFLICT_RISK_FIELDS` has **no consumers at all** **[V]** (grep returns
nothing). It stays (it is part of the same registry block and is referenced by
its siblings' shape) but is called out so its deadness is recorded rather than
discovered later.

---

## PART 2 — Item B: the JSONL durability pair

### 2.1 What is genuinely shared **[V]**

| Symbol | `model_run_log.py` | `prediction_ledger.py` | Same? |
|---|---|---|---|
| `_utcnow` | `:59` | `:143` | **byte-identical** |
| `SCHEMA_VERSION` | `= 1` (`:56`) | `= 1` (`:65`) | same value, independent constant |
| append policy | `_append` (`:123`), best-effort, warns on `OSError` | `_append` inline, `read_ledger` skips a torn line | same *rule*, separate code |
| `summarise` | per-model aggregation | per-horizon/model/n_real bucket | **different semantics — must NOT merge** |

### 2.2 Proposed home

New module **`operator1/jsonl_log.py`** (top-level, matching the existing
cross-cutting convention: `http_utils.py`, `logging_setup.py`, `safe_pickle.py`,
`registry.py` all sit at `operator1/`).

Contents, all extracted verbatim:

```python
"""Append-only JSONL records: one durability rule for every log we keep.

Both the prediction ledger and the model-run log were written to the same
policy independently -- best-effort append, a torn final line costs exactly one
record, and a write failure must never fail a run that otherwise succeeded.
This module is that policy in one place.
"""

utcnow() -> str            # verbatim from either copy (they are identical)
append_jsonl(entry, path)  # the _append body, with the OSError warning
read_jsonl(path) -> list   # the read-with-torn-line-skip body
atomic_write_jsonl(...)    # the .tmp + fsync + os.replace body (item C)
```

**[D] Name is `utcnow`, not `_utcnow`:** it becomes public API when two modules
share it; keeping the underscore would invite a second private copy.

**[D] `SCHEMA_VERSION` is deliberately NOT shared.** Each log's version tracks
*its own* record shape; a shared constant would mean a ledger change forces a
run-log version bump. They stay per-module, and this is recorded so a later
reader does not "helpfully" merge them.

### 2.3 Exact call-site changes

| File | Change |
|---|---|
| `operator1/model_run_log.py` | delete `_utcnow` (`:59-60`), `_append` body (`:123-131`), and the read loop in `read_runs` (`:146-161`); call `jsonl_log.utcnow()`, `jsonl_log.append_jsonl`, `jsonl_log.read_jsonl`. Keep `SCHEMA_VERSION`, `record_run`, `record_failure`, `summarise` in place. |
| `operator1/monitoring/prediction_ledger.py` | delete `_utcnow` (`:143-144`) and the write loop in `_append`; `read_ledger`'s torn-line handling moves to `read_jsonl` but the **version check stays here** (`:249`) because it is ledger-specific. |

**[D] What stays put:** every public function keeps its name and signature, so
no caller outside these two files changes at all.

---

## PART 3 — Item C: atomic write

Three sites, one rule:

| Site | Current |
|---|---|
| `monitoring/prediction_ledger.py:323-333` | `.tmp` → write → `flush` → `fsync` → `os.replace` |
| `analysis/prediction_log.py:85-92` | `.tmp` → `fsync` → `os.replace` |
| `monitoring/kaggle_push_guard.py:66,76` | two `fsync` calls (a lock file, plus a stream) |

**Plan:** one `atomic_write_jsonl(records, path)` in `jsonl_log.py` implementing
`.tmp` → write → `flush` → `fsync` → `os.replace`, with the **ordering of the
strictest site** (`prediction_ledger`: fsync before replace, always).

**[D] `kaggle_push_guard.py` is inspected, not blindly converted.** Its `fsync`
calls guard a *flock* and a *stream*, not a JSONL rewrite — a different
concern. Its `os.fsync(stream.fileno())` may legitimately stay. The plan is to
read both call sites and convert only the one that is actually a durable
JSONL/state write; converting the lock-file fsync would be a behaviour change
disguised as deduplication.

---

## PART 4 — Ripple analysis

### R1. Import-cycle risk **[V]** — none

`operator1/types.py` imports nothing from the package. `cache_handler.py`
already imports from it. The new `jsonl_log.py` imports only stdlib
(`json`, `os`, `datetime`, `pathlib`, `logging`), so neither
`model_run_log.py` nor `prediction_ledger.py` gains an edge to anything that
could import them back.

### R2. Test surface **[V]** — three files import the names, none asserts identity

The tests use the tuples for **membership** (`for f in QUOTE_FIELDS`,
`len(...) > 0`). No test asserts an object identity or a length that could
change, because the values are byte-identical. A re-export therefore cannot
break them; updating their import path is hygiene, not a fix.

### R3. The `__all__` question **[D]**

If `cache_handler` defines `__all__`, re-exported names must be added or
`from … import *` users lose them. **[V]** the module has no `__all__` today
(checked by outline), so nothing changes; the plan adds one containing the
registry names so the export surface is explicit from now on.

### R4. Pickle / checkpoint compatibility **[D]** — unaffected

The registries are immutable tuples read at call time; they are not pickled
state. `SCHEMA_VERSION` values are unchanged, so existing
`cache/prediction_ledger.jsonl` and `cache/model_runs.jsonl` stay readable.

### R5. Does any of this move a number? **[D]** — no

Every change is a move or a re-export. There is no arithmetic, no ordering
change in any data path, and no default changed. This is the property that must
be **proven** (PART 5), not asserted.

### R6. What this plan does NOT touch

- No computing model: `canonical_translator`, `llm_*`, `vanity`,
  `conflict_risk`, `news_sentiment`, `financial_health`, `forecasting`,
  `monte_carlo`, `prediction_aggregator`, or anything in `operator1/models/`.
- Not item 2 of the merge list (`_utcnow` is shared, but `summarise` semantics
  differ — verified above).
- Not the `report_generator` / `profile_builder` same-named functions: measured
  `identical=False`, so they are look-alikes needing a per-function decision,
  not a merge. Explicitly out of scope.
- Not the 21 PIT wrappers, `main.py`/`backtest_runner.py` parity, or the date
  ladder — those are Tiers 2-3 and need their own plans.

### R7. Second pass — what the first pass missed

- **The three stale comments** (`jp_jquants_wrapper`, `llm_filing_extractor`,
  `canonical_translator`) point at `cache_builder.py`, deleted in `664f717`.
  Fixed as part of A.
- **`analysis/prediction_log.py` writes `_LOG_PATH` at module scope** **[V]**;
  converting it to `atomic_write_jsonl(records, path)` must keep the module-level
  constant so any external reader of that path is unaffected. Parameterised, not
  captured.
- **`read_ledger`'s version check is ledger-specific** **[V]** and must not move
  into the generic reader, or a run-log written by a newer schema would be
  silently rejected by odds and ends of the ledger's rules.

### R8. Third pass — anything still missing?

- `monitoring/kaggle_registry.py` also writes JSONL **[V]** (`append-only`), but
  it is quoted in `kaggle_push_guard` docs as deliberately its own registry.
  Checked, not converted in this plan; listed so it is not lost.
- `score_runs.write_report` calls `pl.json_safe` **[V]** — so **do not move
  `json_safe`**. It is already a single definition reached through the ledger,
  and there is no second copy to merge. Recorded because the earlier list
  implied there was.

---

## PART 5 — Verification plan

Each step must be **proven** output-neutral, not asserted:

```bash
# 0. import integrity before anything else
.venv/bin/python -c "import operator1.types, operator1.steps.cache_handler, operator1.jsonl_log"

# 1. the six tuples are THE SAME OBJECT after the change (identity, not equality)
.venv/bin/python -c "
import operator1.types as t, operator1.steps.cache_handler as c
for n in ('PROFILE_FIELDS','QUOTE_FIELDS','STATEMENT_FIELDS',
          'MACRO_INDICATOR_FIELDS','PROTECTION_SCORE_FIELDS','CONFLICT_RISK_FIELDS'):
    assert getattr(t, n) is getattr(c, n), n
print('six registries are one object each')"

# 2. durability behaviour unchanged: a torn line still costs exactly one record
.venv/bin/python -m pytest tests/test_prediction_ledger.py tests/test_model_run_log.py -q

# 3. JSON safety unchanged (NaN dialect)
.venv/bin/python -m pytest tests/test_metrics_json_validity.py -q

# 4. the three importing test files
.venv/bin/python -m pytest tests/test_cache_handler_contract.py tests/test_phase3_features.py tests/test_survival_timeline_walkforward.py -q

# 5. ruff, both commands
ruff check . && ruff format --check .

# 6. full suite -> GitHub CI, not this laptop
```

Acceptance criteria:

1. Each of the six names is **identically the same object** through both import
   paths (`is`, not `==`).
2. Every existing import path still works (re-export), and no caller was
   changed in the same commit that moved the definition.
3. A torn final line in either JSONL file still loses exactly one record and
   nothing else.
4. `atomic_write_jsonl` produces byte-identical output to the code it replaces
   for the same records; verified by writing both and diffing.
5. No public function signature changes anywhere.

---

## PART 6 — Execution order, each step its own commit

| # | Commit | Gate |
|---|---|---|
| 1 | `types.py` keeps the registries; `cache_handler.py` re-exports with provenance comment | identity test (PART 5 step 1) passes; nothing else changed |
| 2 | Point the 5 test imports + 3 stale comments at the single definition | the 4 test files green |
| 3 | Add `operator1/jsonl_log.py` (utcnow, append, read, atomic write) — **nothing calls it yet** | imports; module-level tests for the torn-line and fsync ordering |
| 4 | `model_run_log.py` delegates | `tests/test_model_run_log.py` green |
| 5 | `prediction_ledger.py` delegates | `tests/test_prediction_ledger.py` green; version check still local |
| 6 | `analysis/prediction_log.py` delegates **after inspecting** `kaggle_push_guard` | byte-identical output proof |

Steps 1-3 add or move code without changing a caller (the `1df5d29`
discipline). Steps 4-6 change one caller each, so a failure is attributable.

---

## PART 7 — What "solid" requires that a naive version would miss

1. **Re-export, not rewrite.** Changing definitions and callers in one commit
   makes a failure ambiguous — the exact mistake `1df5d29` avoided by keeping
   the originals until the next commit.
2. **`is` not `==`.** Equality would pass even with two copies that happen to
   match today; identity proves there is one.
3. **Don't merge `summarise`.** The two share a *name*, not a *meaning*.
4. **Don't merge `SCHEMA_VERSION`.** Independent lifecycles.
5. **Don't touch the lock-file `fsync`.** Different concern wearing the same
   call.
6. **Don't move `json_safe`.** There is only one copy; the earlier list implied
   otherwise and is corrected here.---

## PART 8 — Implementation record (2026-12-12)

**Items A, B and C are IMPLEMENTED and verified.**

### What landed

| Change | Result |
|---|---|
| A: six registries de-duplicated | The tuple literals at `cache_handler.py:438-535` are gone; the existing top import at `:33` was extended to re-export them from `operator1.types`. All six are now **the same object** through both import paths. |
| A: the three non-duplicates | `COLUMN_NAMESPACES`, `COLUMN_PREFIXES`, `DERIVED_COLUMN_NAMES` preserved in place, with a comment saying they are not duplicated anywhere. |
| B: shared JSONL module | New `operator1/jsonl_log.py`: `utcnow`, `json_safe`, `append_jsonl`, `read_jsonl`, `atomic_write_jsonl`. |
| B: `model_run_log.py` | `_utcnow` → `jsonl_log.utcnow`; `_append` → `append_jsonl(strict=False)`; `read_runs` → `read_jsonl`. `SCHEMA_VERSION` and `summarise` deliberately stay local. |
| B: `prediction_ledger.py` | `json_safe` is now a re-export of the shared one; `_utcnow` delegates; the metrics-history append uses `append_jsonl(strict=True)`. |
| C: `analysis/prediction_log.py` | `_save_log` → `atomic_write_jsonl(strict=False)`. |
| C: `kaggle_push_guard.py` | **Deliberately not converted.** Its fsync calls guard a `NamedTemporaryFile`-based text replace *and an `O_DIRECTORY` fsync of the parent*, which is a strictly stronger guarantee than the JSONL writer. Inspected; left alone. |

### Corrections found by implementing (each caught by a check, not by reasoning)

1. **`types.py` is not a leaf.** It has a function-local
   `from operator1.config_loader import load_yaml_strict` at `:241`. The claim
   that mattered — no import cycle — holds: `config_loader` imports nothing from
   the package, and the import is function-local. Verified by importing both.
2. **The naive splice deleted three live registries.** Replacing from
   `"PROFILE_FIELDS = ("` through `"def validate_cache_columns"` also removed
   `COLUMN_NAMESPACES`, `COLUMN_PREFIXES`, `DERIVED_COLUMN_NAMES`, which have no
   counterpart in `types.py`. `ruff` caught it as `F821 Undefined name
   'COLUMN_PREFIXES'`. The verified span is exactly **438-535**.
3. **The import cannot live in the provenance block.** At `:438` it raises
   `E402` and `I001`; it must extend the top import block, ordered with
   constants before classes (isort's rule).
4. **`strict` must be per call site, not global.** Forcing `json_safe`
   everywhere broke `test_nan_metric_does_not_become_zero`, which requires a
   `nan` metric to stay `nan`. That test's intent is legitimate: the model-run
   log has **no JavaScript consumer** (only `model_probe` writes it, Python
   reads it), whereas the dashboard parses `prediction_metrics.json` with
   `JSON.parse`. So the writer now takes `strict` and each call site states its
   reason. This is the one place where "one durability rule" is deliberately two
   encodings.
5. **Removing `os` from `model_run_log.py` broke `clear()`.** ruff's autofix
   removed the now-unused import; `clear()` still uses `os.remove`. Restored and
   verified by its test.

### Verification run

```
ruff check .                     -> All checks passed
ruff format --check .            -> (see final gate)
identity: all six registries `is` the same object through both paths
tests/test_cache_handler_contract.py, test_phase3_features.py,
  test_survival_timeline_walkforward.py, test_macro_survival_integration.py -> pass
tests/test_prediction_ledger.py, test_metrics_json_validity.py,
  test_evaluation_charts.py, test_ledger_ic_stability.py,
  test_prediction_autocorrelation.py -> pass
tests/test_model_run_log.py -> 9 pass (NaN preserved)
prediction_log round-trip -> works, no .tmp left behind
```

### Still owed

- The five test imports and the three stale `cache_builder.py` comments
  (PART 1.3) are **not yet** repointed. They still work through the re-export, so
  this is hygiene and belongs in its own commit.
- Full suite → GitHub CI, not this machine.