# Qlib structural adoption — registry, entry points, data-first documentation

## Correction of my earlier position

I previously rejected Qlib's structure on grounds that were partly effort-avoidance.
Restating those rejections honestly:

| What I said | Why it was wrong |
|---|---|
| "`init_instance_by_config` is risky — a config typo could select the wrong model" | True of *config-file* indirection. Qlib's actual value is the **Registry + `get_callable_kwargs`**: one declaration per component instead of six parallel dicts and a 149-line if/elif. That risk is avoidable by registering **callables in code**, not names in YAML. |
| "`try_kwargs` hides bugs" | Correct for signature-mismatch swallowing. Wrong to reject the *whole pattern* because of one optional behaviour — I can take the registry and omit `try_kwargs`. |
| "`find_all_classes` auto-discovery would erase our deliberate frozensets" | Correct that auto-discovery is wrong here. Wrong conclusion: **explicit registration is not the same as auto-discovery.** A decorator is explicit, greppable, and keeps the "how is this fed" declaration. |
| "`Serializable` rewrites checkpoint semantics — too much work" | Genuine risk, but that is a reason to *stage* it, not to drop it. It is in this plan as Phase 4 with a round-trip gate. |
| "Nothing needs a common exception base" | Verified true today (nothing catches them as a family), but that is an argument for *deferring*, and the ADR records it rather than silently dropping it. |

The constraint that does not move: **data processing and result correctness must not change.**
Every phase below is either behaviour-preserving or gated by a test that proves the
numerics are unchanged.

---

## Phase 1 — Component Registry (the real Qlib adoption)

### The problem, measured

`operator1/model_probe.py` registers 26 models across **six** parallel structures:

```
_SERIES_MODELS      7 entries   (which models take a series)
_CACHE_MODELS      14 entries   (which take a cache)
_NO_INPUT_MODELS    5 entries   (which build their own input)
SLOW                4 entries   (runtime classification)
STATEFUL            1 entry     (determinism caveat)
EXPECTED_MODEL_NAME 2 entries   (fallback detection)
```

plus `_dispatch()`: **26 `if name == "..."` branches over 149 lines** — verified as
the only such dispatch in the codebase, so this is a single, contained fix.

Adding one model today requires editing **up to six** places, and forgetting one
fails silently (a model in `_CACHE_MODELS` but missing from `_dispatch` raises
`KeyError` only at probe time; a model missing from `SLOW` just takes minutes).

### The design

New module `operator1/registry.py`, modelled on Qlib's `Registry` +
`get_callable_kwargs` but **code-registered** (no YAML, no dynamic import by
string):

```python
@dataclass(frozen=True)
class Component:
    name: str
    call: Callable[..., Any]          # the adapter that builds the real call
    input_kind: Literal["series", "cache", "none"]
    slow: bool = False
    stateful: bool = False
    expected_model_name: str | None = None
    description: str = ""             # one line, shown by the CLI


class Registry:
    def register(self, component: Component) -> None: ...
    def get(self, name: str) -> Component: ...          # KeyError naming close matches
    def names(self, *, kind: str | None = None) -> list[str]: ...
    def __contains__(self, name: object) -> bool: ...
    def __iter__(self) -> Iterator[Component]: ...
    def __len__(self) -> int: ...


MODELS = Registry()
```

Registration sits next to each model's adapter, or in one block at the bottom of
`model_probe.py`:

```python
MODELS.register(Component(
    name="fit_ets",
    call=lambda data, **kw: fit_ets(data, n_forecast=kw.get("n_forecast", 21)),
    input_kind="series",
    description="Holt-Winters ETS on a price series",
))
```

### Why `call` is a lambda and not a dotted string

Qlib resolves `"module.Class"` at runtime because its components are user-supplied
plugins. Ours are ours. A code reference is greppable, type-checks, fails at
import rather than at probe, and cannot select an unintended model from a typo'd
string. This keeps the registry benefit and drops the risk I originally objected to.

### Call-site changes (exhaustive)

| File / symbol | Change |
|---|---|
| `operator1/registry.py` | **new** — `Component`, `Registry`, `MODELS` |
| `model_probe.py::model_inputs` | `MODELS.get(name).input_kind` switch |
| `model_probe.py::_dispatch` | **deleted** (149 lines); `probe()` calls `MODELS.get(name).call(...)` |
| `model_probe.py::is_seed_sensitive` | keep as-is (unrelated concern) |
| `model_probe.py` `_SERIES_MODELS`/`_CACHE_MODELS`/`_NO_INPUT_MODELS` | removed; replaced by `Component.input_kind` |
| `operator1/model_probe.py` `SLOW`/`STATEFUL`/`EXPECTED_MODEL_NAME` | removed; folded into `Component` |
| `model_probe.py::_run_registry_cli` | `sorted(_SERIES|_CACHE|_NO_INPUT)` → `MODELS.names()`; `--skip-slow` uses `c.slow` |
| `operator1/monitoring/model_tests.py` | check whether it enumerates models; if so route through `MODELS` |
| `tests/test_model_probe.py` (103 tests) | must pass unchanged — this is the gate |

### Verification gate

The 103 existing tests in `tests/test_model_probe.py` are the contract. If they
pass unchanged, the registry is behaviour-identical: same inputs, same calls, same
`oracle()` fingerprints, same fallback detection. Additional test:
`test_registry_is_the_single_source` asserting the six deleted structures no
longer exist.

---

## Phase 2 — Entry points (childish runners → one documented surface)

### What the runners actually are

| file | verdict |
|---|---|
| `run.py` | **keep** — interactive launcher |
| `backtest_runner.py` | **keep** — staged runner (`--stage`, `--run-dir`, `--validate`) |
| `run_backtest_staged.py` | **keep, demote** — it is the supervisor that spawns `backtest_runner.py` per sub-stage; that is a real capability (fresh process per stage ⇒ fresh timeout window) |
| `run_full_backtest_part1..4.py` | **delete** — its own header tells you to run `backtest_runner.py --stage 1` first, then re-runs the same 10 models by hand; `part2/3/4` are untracked |
| `run_lean_backtest.py` | **delete** — "evades per-process timeouts"; now covered by `run_backtest_staged.py` |

### The documentation surface that replaces them

`HOW-TO-RUN.md` currently documents **only** `python run.py`. New section,
Qlib-style: one table of every way to start the pipeline, what each is for, and
what it writes.

```
Operator 1 has exactly three entry points. Everything else was scratch work.

| Command | Use it for | Writes |
|---|---|---|
| python run.py | interactive: menus, key setup | run dir |
| python main.py --market … --company … | one-shot scripted run | run dir |
| python backtest_runner.py --stage N | resumable staged backtest | run dir + checkpoints |
| python run_backtest_staged.py | all stages, one process each | run dir + per-stage logs |
```

Plus: `docs/` short page per entry point? **No** — `HOW-TO-RUN.md` is the single
place. Adding a `docs/` tree is how documentation rots.

---

## Phase 3 — Provenance-visible results (make runs self-describing)

Already built: `operator1/monitoring/provenance.py`. Missing: making a run's
result *point at* its provenance, so a result file is never orphaned from the code
that made it.

| File | Change |
|---|---|
| `operator1/pipeline_state.py::save` | add `provenance` (the record dict) to the human-readable `config.json` it already writes |
| `main.py` | pass the `capture()` return value into the state build |
| `dashboard.py` | show commit/branch/dirty in the run header *(optional, last)* |

Behavioural impact: **none** — this only adds a key to a JSON file nobody parses
for control flow. Verified by grep that `config.json` has no consumers.

---

## Phase 4 — `Serializable` for checkpoint fields (staged, gated)

### Current state

`pipeline_state.save()` computes a `skip_keys` set, tries `pickle.dumps` per key,
and on failure *salvages* by cloning the object and nulling non-picklable
sub-fields (lines 229–280). That is 52 lines of control flow expressing a policy
Qlib states declaratively.

### Target

```python
class PersistedState(Serializable):
    exclude_attr = ("cache", "linked_caches", "_secrets", "_llm_client", "_pit_client", ...)
```

with `Serializable.__getstate__` filtering by `include` > `exclude` > leading-underscore.

### Why this is Phase 4 and gated

The salvage logic is load-bearing: it currently strips fitted model objects from
`ForwardPassResult.model_states`. Replacing it changes what a checkpoint contains,
which changes what resume restores.

**Gate:** before/after comparison of `pickle.load(state_*.pkl).keys()` and each
object's attributes for a real checkpoint, plus the 47 resume/checkpoint tests.

If the gate cannot pass without changing resume semantics, this phase stops and
the finding is recorded — the same discipline as the Monte Carlo revert.

---

## Phase 5 — Deferred, with reasons (not silently dropped)

Recorded as ADRs in `docs/adr/` — two short files, not a tree:

- **ADR-001: no config-string instantiation.** Rationale: fixed component set; a
  code reference cannot silently resolve to the wrong model. (This is the honest
  version of my earlier "too risky" objection.)
- **ADR-002: no shared exception base.** 18 exception classes inherit `Exception`;
  verified nothing catches them as a family, so a base class would be structure
  with no consumer. Revisit if a caller ever needs `except Operator1Error`.
- **ADR-003: no `find_all_classes` auto-discovery.** Registration is explicit so
  each model states how it is fed. Auto-discovery would erase that.

---

## Ripple analysis — pass 1

| Area | Impact | Mitigation |
|---|---|---|
| `test_model_probe.py` (103 tests) | must pass unchanged | Phase 1 gate |
| `_run_registry_cli` | enumerates models | route through `MODELS.names()` |
| `kaggle_runner.py` | invokes `-m operator1.model_probe` | CLI contract unchanged |
| `model_tests.py` | may enumerate models | check + route |
| `pipeline_state.save` | adding a key | additive only |
| Deleted runners | nothing imports them (verified) | confirm again before `git rm` |
| `HOW-TO-RUN.md` | rewritten section | docs only |

## Ripple analysis — pass 2 (what pass 1 missed)

1. **`probe()` passes `**kwargs` to `_dispatch`.** With `Component.call` as a
   lambda taking `**kw`, the per-model defaults (`n_forecast=21`) move inside the
   lambda. Risk: a caller passing `n_forecast` explicitly must still override —
   `kw.get("n_forecast", 21)` preserves that. Test each of the 7 series models
   with an explicit `n_forecast`.
2. **`_dispatch` returns lazily-imported models.** Moving imports to module scope
   would make `import operator1.model_probe` drag in torch. **Keep the imports
   inside the lambdas** — the registry must not change import cost.
3. **`_garch` special-case**: `_dispatch` computes `returns = np.diff(...)/data`
   before calling. That belongs in the lambda, not the registry — the registry
   stores *adapters*, not transformations. Verified no other model needs
   pre-processing except `select_features_mrmr` (column selection) and
   `compute_ownership_contagion` (holder fixtures); all three go in their lambdas.
4. **`SLOW`/`STATEFUL` are used by tests.** `test_model_probe.py` likely imports
   them directly; removing the module-level names breaks collection. **Keep
   module-level aliases** computed from the registry:
   ```python
   SLOW = frozenset(c.name for c in MODELS if c.slow)
   ```
   so external references keep working while there is one source of truth.
5. **Deleting `run_full_backtest_part1.py` is a git-tracked delete**;
   `part2/3/4` are untracked so `git rm` fails on them — use plain `rm` for those.
6. **`HOW-TO-RUN.md` is referenced from `README.md`.** Changing its section
   headings can break anchors; verify no cross-links break.
7. **`docs/adr/` is new**; `.gitignore` must not exclude `docs/`.
8. **ruff**: `registry.py` must be clean, and the 149-line deletion must not leave
   unused imports (`np`, `DEFAULT_SEED` usage moves).

## Ripple analysis — pass 3

- **Does anything pickle `Component`?** No — it lives only in the module.
- **Circular import risk**: `registry.py` must import nothing from `operator1.models`
  (the lambdas import lazily). Verified by keeping `registry.py` stdlib-only.
- **Does the CLI `--skip-slow` output change?** Order must stay sorted for stable
  output; `MODELS.names()` returns sorted.
- **Does `oracle()` change?** No — it fingerprints results, not names.
- **`probe()` public signature** unchanged (`name, data=None, *, seed, **kwargs`).
- **Data path untouched**: no change to `pit_merge`, `cache`, feature engineering,
  or any model's mathematics. This is the constraint that matters most.

---

## Ripple analysis — pass 4 (findings from verification, before coding)

I checked the three riskiest assumptions instead of inferring them.

**1. `tests/test_model_probe.py` imports all six structures directly — CONFIRMED.**
Lines 25-31: `_CACHE_MODELS`, `_NO_INPUT_MODELS`, `_SERIES_MODELS`, `SLOW`,
`STATEFUL` are imported by name, and `PROBEABLE = sorted(... | ... | ...)` is
built from them at module scope. Removing the module-level names would break
**collection** of 103 tests, not just their assertions.
→ The plan's alias requirement is mandatory, not optional:
```python
_SERIES_MODELS = frozenset(c.name for c in MODELS if c.input_kind == "series")
_CACHE_MODELS  = frozenset(c.name for c in MODELS if c.input_kind == "cache")
_NO_INPUT_MODELS = frozenset(c.name for c in MODELS if c.input_kind == "none")
SLOW = frozenset(c.name for c in MODELS if c.slow)
STATEFUL = frozenset(c.name for c in MODELS if c.stateful)
EXPECTED_MODEL_NAME = {c.name: c.expected_model_name for c in MODELS if c.expected_model_name}
```
One source of truth (the registry), zero test churn.

**2. `model_tests.py` does not enumerate models — CONFIRMED.** No reference to
any of the six structures. No change needed there. One fewer file to touch.

**3. Deleting the runners is NOT free — NEW FINDING miss by passes 1-3.**
`tests/test_audit_fixes.py:35` reads `run_full_backtest_part4.py` as text and
asserts a bare `except:` was removed from it. Deleting the script without the
test fails the suite.

Investigated the coupling: that test polices a `_sf()` helper defined *only* in
`run_full_backtest_part4.py`. Verified the same logic already exists in real code
**five times over** (`hedge_fund/types.py::_sf`, `prediction_aggregator.py`,
`profile_builder.py`, `options_signals.py`, `backtest_runner.py::_safe_float`).
So deleting the script loses no behaviour, and the watchdog test becomes
meaningless.
→ **Delete `test_sf_does_not_swallow_interrupts` together with the script**, and
say so explicitly in the commit message. Do not silently drop a test.

**4. `logging_setup.py:6` mentions `run_full_backtest_part4.py` in a docstring** —
a historical note about logging formats. Keeping a stale reference to a deleted
file is worse than rewriting the sentence. → update the docstring to describe the
format without naming a dead script.

**5. Ordering hazard**: `part2/3/4` are untracked, `part1` is tracked.
`git rm` on an untracked path errors out and aborts the whole command.
→ issue `git rm run_full_backtest_part1.py` and `rm run_full_backtest_part{2,3,4}.py
run_lean_backtest.py` as separate operations.

## Execution order and gates

1. Phase 1 registry → **103 model_probe tests must pass unchanged**
2. Phase 2 entry points → **full suite green**; `git rm` tracked, `rm` untracked
3. Phase 3 provenance in config.json → **additive; grep proves no consumer**
4. Phase 4 Serializable → **checkpoint round-trip gate; stop if it fails**
5. Phase 5 ADRs → docs only
6. `ruff check` + `ruff format --check` + full suite at every phase boundary

## Files touched (complete list)

**New:** `operator1/registry.py`, `tests/test_registry.py`,
`docs/adr/ADR-001-no-config-instantiation.md`,
`docs/adr/ADR-002-no-shared-exception-base.md`,
`docs/adr/ADR-003-no-auto-discovery.md`

**Modified:** `operator1/model_probe.py` (registry + delete `_dispatch`),
`operator1/pipeline_state.py` (config.json provenance; Phase 4 gated),
`main.py` (pass provenance), `HOW-TO-RUN.md`, `tests/test_model_probe.py` (only if
it asserts the deleted internals — prefer keeping them as aliases)

**Deleted:** `run_full_backtest_part2.py`, `run_full_backtest_part3.py`,
`run_full_backtest_part4.py` (untracked, plain `rm`), `run_lean_backtest.py`,
`run_full_backtest_part1.py` (`git rm`)
---

# IMPLEMENTATION RECORD (2026-12-09)

## Phase 1 — Registry: DONE, gate passed

| Item | Result |
|---|---|
| `operator1/registry.py` | new, 179 lines — `Component`, `Registry` |
| `operator1/model_probe.py` | six structures → 26 `MODELS.register(...)`; `_dispatch` reduced from 149 lines to a 2-line lookup |
| Registry contents vs original | **identical** — verified by importing the original module as a separate spec and diffing all six sets |
| **Gate: `tests/test_model_probe.py`** | **101 passed, 2 skipped** — unchanged, both before and after the migration |
| `tests/test_registry.py` | new, 11 tests |
| Adapter smoke check | all 26 registered adapters resolve; kind split 7 series / 14 cache / 5 none |

The six legacy names are kept as **derived** aliases so `test_model_probe.py`
imports still work and there remains exactly one source of truth:

```python
_SERIES_MODELS = frozenset(MODELS.names(kind="series"))    # etc.
```

## Phase 2 — Entry points: DONE

Deleted (childish documentation-by-script):

| file | why |
|---|---|
| `run_full_backtest_part1.py` | tracked — `git rm`; its header told you to run `backtest_runner.py --stage 1` first |
| `run_full_backtest_part2.py` | untracked — `rm` |
| `run_backtest_staged.py` | **kept** — a real supervisor (fresh process per stage) |
| `run_lean_backtest.py` | tracked — `git rm`; superseded by the above |

Kept: `run.py`, `main.py`, `backtest_runner.py`, `run_backtest_staged.py`.

Two consequences the pass-4 analysis predicted, both handled explicitly:

1. `tests/test_audit_fixes.py::test_sf_does_not_swallow_interrupts` read
   `run_full_backtest_part4.py` as text. **Removed, with a comment recording why**
   and noting the guarded logic still exists in five places in real code.
2. `operator1/logging_setup.py` docstring named the deleted script. Rewritten to
   say "the backtest runners" without naming a dead file.

Documentation replaced the scripts: `HOW-TO-RUN.md` gained an **Entry points**
section — one table of the three ways to start the pipeline, a flag table, and a
table of where results go (including `provenance.jsonl`). Also fixed a missing
markdown table separator.

## Phase 3 — Provenance in results: DONE

- `PipelineState.provenance` attribute (optional).
- `save()` writes it into `config.json` **only when present** — verified: a run
  without provenance has no `provenance` key at all (not `null`).
- `main.py` passes the `capture()` record into the state build.
- End-to-end verified: `config.json` carries commit `2e414b05`, `dirty: True`.

## Phase 4 — Checkpoint serialization: DONE (narrow, verified)

The investigation above changed what this phase is. Outcome:

| Change | Detail |
|---|---|
| `PipelineState.PICKLE_EXCLUDED` | the 13 excluded names are now a documented class constant, each entry grouped and explained (large frames / live clients), instead of a literal buried in `save()` |
| `save()` | uses the constant; behaviour identical (same 13 names, same parquet writes) |
| Salvage net | **kept**, and its behaviour documented in place with the measurements that justify keeping it |
| `tests/test_pipeline_state_pickle.py` | new, **15 tests** — the exclusion policy and the forced salvage path |

### Why the salvage net was kept rather than deleted

It looked like clutter and it never fires on real data. Both true. But deleting it
would remove protection for the *default* case: 149 of 150 result dataclasses do
not define `__getstate__`, so a future one holding something unpicklable would go
from "degraded, with a warning" to "checkpoint save fails". The tests now force
the path, so it can never rot unnoticed.

### Gates, all passed

| Gate | Result |
|---|---|
| All 72 result dataclasses set on a state and saved | **0 salvage events**, 0 raises — unchanged from before |
| Round-trip of those types through `save -> restricted_load` | **67 round-tripped**, 5 skipped (need required args) |
| Forced salvage control (object holding a lambda) | fires, nulls the attribute, keeps `total_days` |
| **Non-vacuity proof** | disabling the salvage net makes 2 tests fail; restored byte-identical (`diff` empty) |
| checkpoint / resume / staged / runner suites | **62 passed**, 0 failed |
| All 13 excluded names exist on a fresh instance | verified (no stale name silently doing nothing) |
| Credentials never on disk | verified by byte-scan for a planted key |

## Phase 5 — ADRs: DONE

`docs/adr/ADR-001-no-config-instantiation.md`,
`ADR-002-no-shared-exception-base.md`, `ADR-003-no-auto-discovery.md`.
`docs/` is not gitignored (verified).

## Ruff

`ruff check` clean across `operator1/ scripts/ tests/ config/ main.py run.py
backtest_runner.py`; `ruff format --check` clean on 320 files; all modules
compile.

---

# INVESTIGATION: "there is still a bare pickle.load at pipeline_state.py:1299"

Reported 2026-12-09. **Not reproducible**, and I checked exhaustively rather than
assuming. Recording the method and the result so this cannot be re-litigated.

## What I checked

| Check | Result |
|---|---|
| `wc -l operator1/pipeline_state.py` | **596 lines** — there is no line 1299 |
| `grep -n "pickle.load" operator1/pipeline_state.py` | **zero matches** |
| Every `.py` at line 1299 across the repo | 21 files have ≥1299 lines; **none** has `pickle.load` there |
| Any file, any extension, lines 1290–1310 | **zero** matches |
| Backups (`*.bak`, `*.orig`, `*.rej`, `*~`, `*.save`, `*.tmp`) | none |
| Symlink / CRLF line-ending shift | not a symlink; 0 CRLF (so no viewer offset) |
| Duplicate `pipeline_state.py` trees | only `.pyc` cache + two Kaggle archive copies |
| The archives | 567/568 lines, `pickle.load` at 383/454–455/469–470 — **not** 1299 |

The live file's three former load sites are now:

```
411: state_dict = restricted_load(pkl_path)
483: return restricted_load(pkl)
497: return restricted_load(pkl)
```

## Why the report was still worth taking seriously

The concern is legitimate even though the line number is not: **a stale copy of
this file ships to Kaggle**, and a stale copy *does* contain bare `pickle.load`.
Two archived trees under `cache/kaggle/` hold `pipeline_state.py` with 3 bare
loads each. So "is an unsafe loader reaching the remote run?" was the right
question.

## The answer, verified

`operator1/monitoring/kaggle_runner.py` builds the dataset from `REPO_ROOT` and
**`cache` is in `_IGNORE_DIRS`**:

```
cache ignored: True   ->  cache/kaggle/... is never copied
```

So the bundle ships the live `operator1/pipeline_state.py`:

```
lines: 596
bare pickle.load: 0
restricted_load call sites: 4
```

The archived copies are inert history. They are also useful history — they are
how the lost PIT fix was recovered — so deleting them would destroy evidence.
Recorded here rather than removed.

## Correction of a related overstatement

I earlier described the safe-pickle work as closing "4 sites". It was **3 load
sites** — the fourth grep hit was `pickle.dump` (writing, not reading). The plan's
Phase-4 gate language said "the 47 resume/checkpoint tests"; the accurate figure
is in the gate run below.

---

# PHASE 4 INVESTIGATION — the salvage loop is a safety net, not a mechanism

Before changing anything I measured what the current code actually does. The
result reframes the phase.

## Measurement 1 — does `save()`'s 52-line salvage loop ever fire?

| Probe | Result |
|---|---|
| All **72** result dataclasses discovered under `operator1/models/` (each set on a `PipelineState` and saved) | **0 salvage events**, 0 saves raised |
| `ForwardPassResult` explicitly holding an unpicklable model in `model_states` (the exact case the comment names) | **0 events** — its `__getstate__` strips first |
| Positive control: a `Holder` object whose `__dict__` contains a lambda | **fires** — strips the attribute, preserves `total_days` |

So the loop is **reachable but never reached by real state**. It is a safety net
for a case the codebase has already solved better, locally, in
`ForwardPassResult.__getstate__`.

## Measurement 2 — is the safety net doing anything useful when it does fire?

It nulls the offending attribute (`setattr(_cleaned, attr, None)`) and keeps the
rest. Whether that is *helpful* depends on the consumer:

* `ForwardPassResult.model_states` -> `stage6_ensemble.py:574` already branches on
  `has_model_states`, and has an explicit **"Path B: forecast-based interpolation
  (staged mode, model_states lost)"**. Losing it is a **handled** state.
* `prediction_aggregator.py:1084` uses `getattr(fp, "model_states", {})` — also
  tolerant of absence.

So a nulled attribute degrades along a path the code already supports. It does not
silently produce a wrong number, which was the risk I originally feared.

## Measurement 3 — the exclusion list

`save()`'s `skip_keys` names 13 attributes. All 13 **exist** on a fresh instance.
A fresh state has 97 attributes; 84 persist. No typo, no stale name.

## What this means for the phase

The original Phase 4 framing — "replace 52 lines of control flow with Qlib's
declarative `include`/`exclude`" — was wrong in an important way. The 52 lines are
**two different things**:

1. **A declarative exclusion list** (13 names) — safely expressible as
   `exclude_attr`, and the natural Qlib adoption.
2. **A defensive salvage path** that real state never triggers, because the one
   type that needs it handles serialization itself.

Replacing (1) is a clean win. Replacing (2) is *not* obviously a win: it is
redundant, but redundancy in a safety net is not the same as a bug, and deleting
it removes protection for any *future* result type that holds something
unpicklable without defining `__getstate__` — which is 149 of 150 dataclasses
today, i.e. the default case.

## Decision

Proceed with a **narrow, verified** change rather than the blanket rewrite:

* keep the exclusion semantics identical (same 13 names, same "write statements
  to parquet" behaviour);
* make the exclusion set a **class-level constant** with a docstring explaining
  each entry, so it stops being a literal buried in `save()`;
* **keep** the salvage fallback, but make its behaviour explicit and tested: a
  property test that injects an unpicklable attribute and asserts (a) the save
  succeeds, (b) the offending attribute becomes `None`, (c) every other attribute
  survives, (d) a warning is logged naming the key. Today none of that is pinned.

That is the honest outcome: adopt Qlib's shape where it clarifies, and do not
delete a working safety net because it looked like clutter. The gate is a
round-trip test over the 72 discovered result types, which currently pass with 0
salvage events and must continue to.
