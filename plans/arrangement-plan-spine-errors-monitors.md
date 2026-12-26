# Arrangement plan: one step spine, one exception root, per-step monitors

**Status:** steps 1–4 IMPLEMENTED and verified. Steps 5–7 (rung 4) **RESOLVED** — the site rewrite was rejected on evidence and the actual gap (R34, no `step_health` producer) is fixed. Author 2026-12-15; updated after R34.

| step | state | evidence |
|---|---|---|
| 1. error root + re-parent + de-dup | **DONE** | `operator1/errors.py`; 14 classes re-parented; 3 duplicates resolved; `tests/test_errors_root.py` 4 passing, **failed before the change** |
| 2. close the ABC fork | **DONE — option (B)**, not (A) | `FnStep(BaseStep)` verified: 17 steps build, `isinstance(one, BaseStep) → True`. (A) was rejected because `BaseStep` gives *definition-time* enforcement the Protocol cannot. |
| 3. `run_steps(tolerate=, monitor=)` | **DONE** | raises by default; every step recorded; `tolerate=` the only way to continue. `tests/test_step_spine.py` 12 passing, **10 of 12 failed before the change** |
| 4. `step_monitor.py` | **DONE** | `StepMonitor`/`StepRun`/`StepRecord`, counters, per-step duration, degraded + fetched marks |
| 5–7. rung 4 onto the spine | **RESOLVED, by a decision rather than the rewrite** — the group-A/B site conversion was **rejected on evidence** (see below). The real gap was **R34**: nothing produced `step_health`, so the report could only print "Not recorded". Now fixed — `SiteRecorder` + `_record_step_site` at the 17 sequential sites, threaded into `_report_run_outcome`. | `tests/test_step_health_producer.py` (13 tests; wiring and burial guards each **proven to fail** against the pre-fix state) |

## Rung 4 measured BEFORE touching it (this changed the approach)

| measure | result |
|---|---|
| step call sites in `main.py` | **18 total**: **17 in `main()`**, 1 in `_fetch_linked_entity` |
| order of the 17 | **exactly `MAIN_PIPELINE_ORDER`**, verified element-by-element |
| sites that are a *bare* step call (import + call + log) | **12** — this table said 8; re-measured twice by reading every `try` body. The earlier 8 came from an AST filter that misread compound `if` blocks containing `logger.` calls as "pure logging" |
| sites that carry **post-processing** in the same `try` | **6** — corrected alongside the row above so the two sum to 18 (12 + 6); the original 8 + 10 was measured by the same filter and inherited its error |
| what every site's `except` does | **all 18 tolerate** — none aborts. Re-measured by AST: **11 log at DEBUG, 7 at WARNING** (the original 10/8 came from the same faulty filter). The absence of any rule for which level is the point: the policy now lives in `PIPELINE_TOLERATED`, and the level is derived from it rather than hand-picked per site |

**Consequence: rung 4 cannot be "replace 18 sites with one `run_steps` call."** Ten sites do
real work around the step:

* read the step's **side result** off the instance (`cross_asset_result`, `options_signal_result`,
  `buying_power_result`, `six_proxy_result`, `_pr_result`, `_sent_result`) and log or forward it;
* compute an input first (`_peer_caches`, `_geo_segs`, `_gleif_subs`, `_is_private`);
* post-process the frame (`cache = cache.copy()`, `cache = compute_private_company_...`).

So the honest rung 4 is **not** a bulk rewrite. It is:

1. ~~**The 8 bare sites** move onto the spine directly~~ **SUPERSEDED — rejected on evidence by
   the RESOLVED block below, which is re-measured here as 12 bare sites, not 8. Do NOT resurrect
   this rewrite.** The policy is enforced by two AST tests covering all 18 sites, and the
   step-health producer (R34) now records every site's outcome without changing its shape.
2. **The 10 post-processing sites stay as they are**, but their `except ...: pass`-equivalent
   logging is already converted (R27) and their step is registered in the `tolerate` set, so
   the policy is uniform even while the call shape differs.
3. The **duplicate `derived_variables`** call in `_fetch_linked_entity` is a per-entity helper,
   not part of the sequence, and stays.

**RESOLVED — the guarantee does not require converting the sites.** Measured after writing the
above: the policy is enforced by two AST tests against `main.py` itself, and each was proven to
fail when the code was perturbed:

* `test_pipeline_tolerated_matches_what_main_actually_does` — injected a `raise` into the
  `complexity_signals` handler; the test failed naming `compute_complexity_signals`.
* `test_every_tolerating_step_site_reports_the_failure` — replaced a handler with a bare
  `pass`; the test failed naming `L2571 (compute_complexity_signals)`.

So converting 6 of the 18 sites would produce the *illusion* of one policy while 12 still
hardcoded it, for no additional guarantee. **Not converting is the deliberate choice**, and the
tests are what make it safe: they cover all 18 sites (including the nested
`_fetch_linked_entity` helper at L2148, which `main()` encloses).

**This is a reduction in scope from the plan, stated rather than glossed:** the spine's value
here is (a) the 8 clean sites, and (b) the *policy* — `tolerate` is now one declared set
instead of 18 inline decisions. Fully replacing the other 10 would mean moving their
surrounding logic into step-specific wrappers, which is a larger design change than the
arrangement requires and is not attempted here.
**Predecessor:** the 27 findings of the repo-wide review (`plans/repo-wide-review-ledger.md`)
and the Qlib structure work in `plans/qlib-structure-round3-plan.md`.

## The three things you asked for, restated

1. **Port Qlib's *arrangement*, not its code.** Our functions stay ours.
2. **Why is the ABC not working, and fix it.**
3. **Arrange the code and put monitors on it** so failures are seen, named, and actionable —
   the way Qlib's arrangement does it.

---

## PART 0 — Diagnosis: why the ABC is inert (measured, not guessed)

| # | finding | evidence |
|---|---|---|
| D1 | **`FnStep` does not inherit `BaseStep`.** | `class FnStep():` — no bases. `class BaseStep(ABC)` sits beside it. |
| D2 | **The registry builds `FnStep` for all 17 steps**, never a `BaseStep` subclass. | `build_steps()` constructs only `proc.FnStep` |
| D3 | So the ABC is a **third, unused shape**. `FnStep` satisfies the `Processor` *Protocol* by structure (`isinstance(one, Processor) == True`), so the Protocol works and the ABC is redundant. | measured: `FnStep isinstance Processor → True`; `isinstance(one, BaseStep) → False` |
| D4 | **No production caller.** `grep run_steps\|ordered_steps main.py backtest_runner.py operator1/stages/` → **nothing**. Rung 4 was never done. | — |
| D5 | `main.py` calls the 17 steps at **18 call sites** by hand, each in its own `try`. | AST count |

**So the ABC "isn't working" because it is not in the path.** It is not broken; nothing uses
it. `FnStep` is the adapter that everything uses, and it satisfies the Protocol instead.
That is a design fork I created in rung 1 and never closed.

**The consequence is D5 + D4 together:** because production calls the steps by hand, every
step's failure handling is written *by hand at each of 18 sites* — which is exactly how the
repo acquired 68 broad silent swallows, and why `main.py` (0 silent, 40 warning) and
`backtest_runner.py` (34 silent, 16 warning) diverged. **One spine fixes the class of defect,
not just its instances.**

## PART 0.5 — Donor read at source (Qlib, the arrangement only)

| Qlib file | what the arrangement is | what we take |
|---|---|---|
| `qlib/utils/exceptions.py` | **one root** `QlibException(Exception)`, then `RecorderInitializationError`, `LoadObjectError`, `ExpAlreadyExistError` | a single `Operator1Error` root so every subsystem error is catchable in one place |
| `qlib/data/dataset/handler.py::_run_proc_l` | the runner: `for proc in proc_l: [check is_for_infer] → with TimeInspector.logt(name): proc.fit(df); df = proc(df)` | **the spine**: one loop, one guard, one timing wrapper, per-processor |
| `handler.py::_is_proc_readonly` | all-or-nothing: `if not p.readonly(): return False` | we already have this (`FnStep.is_readonly`, measured per function — F14) |
| `handler.py::setup_data` | `with TimeInspector.logt('Loading data'):` wraps each phase | phase-level timing on the spine |
| `qlib/log.py::TimeInspector.logt` | context manager that logs elapsed per named phase | we already ported it as `logging_setup.timed` (S4, wired) |
| `handler.py` raises | `raise TypeError(...)`, `raise ValueError(...)` — **Qlib does not swallow processor failures**; it fails loudly, and callers decide | the spine must **report, never swallow** — which is precisely the R27 fix, generalised |

**What the donor does NOT do:** it has no `except: pass` around a processor. The arrangement
is "run it, time it, let it raise; a caller that wants to tolerate a failure must say so
explicitly at the call site". That is the rule our 68 swallows violated.

## PART 0.6 — COMPARISON: donor arrangement vs ours, as it stands

| axis | Qlib | ours today | difference | class |
|---|---|---|---|---|
| step object | one `Processor` ABC hierarchy | `Processor` protocol **and** an unused `BaseStep` ABC; `FnStep` uses neither | three shapes for one job | **defect (D3)** |
| runner | `_run_proc_l` — one loop, in `handler.py` | none; `main.py` writes it inline 18× | per-call-site duplication | **defect (D5)** |
| result capture | processors return the frame | `FnStep.on_result` sink (needed, ours produce side results) | deliberate, keep | **deliberate** |
| I/O | processors never fetch | 5 steps fetched (F28), now injectable via `io_args` | ours is more advanced | **deliberate** |
| failure | raises; caller opts in | 68 sites swallowed silently | opposite | **defect (R27)** |
| timing | `TimeInspector.logt` per processor | `timed()` exists, used 7×, **not** on the steps | partially adopted | **gap** |
| exception root | one `QlibException` | **14 unrelated `Exception` subclasses**, 2 duplicate `MissingArtifactError`, 2 duplicate `VerificationError` | no root, real duplicates | **defect (D6)** |

**D6 is a new finding from this measurement:** `MissingArtifactError` is defined **twice**
(`monitoring/analysis_record.py` and `report/run_manifest.py`) and `VerificationError` twice
(`steps/verify_identifiers.py`, `types.py`). Two classes with one name is the F05 duplicate-
registry defect again.

## PART 1 — The arrangement to build

### 1.1 One root exception (`operator1/errors.py`, new)

```python
class Operator1Error(Exception):
    """Root for every error this package defines, so a caller can catch the whole family."""
    #: Subsystem tag, so a monitor can group failures without parsing the message.
    subsystem: str = "core"


class StepError(Operator1Error):        subsystem = "step"
class ClientError(Operator1Error):      subsystem = "client"
class DataError(Operator1Error):        subsystem = "data"
class ConfigError(Operator1Error):      subsystem = "config"
class LeakageError(Operator1Error):     subsystem = "leakage"   # exists already -> re-parent
```

Then **re-parent** the 14 existing classes (`USEdgarError`, `KRDartError`, …) onto
`ClientError`, and de-duplicate the two doubled names, with the old name kept as an alias so
no import breaks.

### 1.2 Close the ABC fork — decide ONE shape

Two options, and I recommend the first:

* **(A) Delete `BaseStep`, keep the Protocol + `FnStep`.** The Protocol already passes
  (`isinstance(one, Processor) == True`); the ABC is a third shape nothing uses; deleting it
  removes a fork and 40 lines. `FnStep` gains the `subsystem` attribute instead.
* **(B) Make `FnStep` inherit `BaseStep`.** Keeps the ABC, but then `BaseStep` must stop being
  abstract-only and both shapes must stay in sync forever.

**Recommendation: (A)**, because the Protocol is the thing that is *measured to work*, and the
ABC was only ever "for new code" — new code that was never written. I will not delete it
silently; the plan names it.

### 1.3 The spine (`run_steps`) becomes real — this is the "arrangement"

`run_steps` already exists and is tested. What is missing is **the monitoring wrapper and the
production caller**. The spine becomes:

```python
for step in steps:
    monitor.step_started(step.name)          # Qlib's TimeInspector.logt equivalent
    try:
        frame = step.apply(frame)
    except Operator1Error as exc:            # declared failure
        monitor.step_failed(step.name, exc, subsystem=exc.subsystem)
        raise                                 # loud by default (Qlib's rule)
    except Exception as exc:                  # undeclared failure
        monitor.step_failed(step.name, exc, subsystem="unknown")
        raise
    finally:
        monitor.step_finished(step.name)
```

and **a call site tolerates a failure only by naming the step**:

```python
run_steps(frame, steps, tolerate={"compute_news_sentiment"})   # explicit, visible, greppable
```

That single change makes R27's defect **structurally impossible**: there is no way to swallow
a step failure without writing the step's name in a `tolerate` set, which a test can count.

### 1.4 The monitors (`operator1/monitoring/step_monitor.py`, new)

Per the observability skill's three pillars, sized to this pipeline:

| pillar | what it records | where it surfaces |
|---|---|---|
| **steps** | per step: name, started/finished, duration, ok/failed, subsystem, exception type | `results["steps"]` on the spine + a `RunManifest` section |
| **metrics** | counters: steps_run, steps_failed, steps_tolerated, steps_degraded (R21's `failed_steps` feeds this) | the existing metric registry (`O6/O7`, already wired) |
| **log** | one WARNING per failure naming the step and subsystem; DEBUG for tolerate-list skips | existing logger |

This is where R18–R27 all land: they were *the absence of this*. Every one of them was
"something went wrong and nothing recorded it".

## PART 2 — Listing: every file and the exact change

| file | change | risk |
|---|---|---|
| `operator1/errors.py` | **new** — `Operator1Error` root + 5 subsystem bases | none (additive) |
| `operator1/features/processor.py` | delete `BaseStep`; `FnStep` gains `subsystem`; keep Protocol | low (0 callers) |
| `operator1/features/processor.py` | `run_steps` gains `tolerate=` and a `monitor=` hook; failures raise by default | **medium** — changes `run_steps` semantics |
| `operator1/monitoring/step_monitor.py` | **new** — record steps/metrics/log | none (additive) |
| `operator1/clients/*.py` (14) | re-parent `*Error` onto `ClientError` | low (aliases kept) |
| `operator1/types.py` | remove duplicate `VerificationError`; keep one, alias the other | low |
| `operator1/report/run_manifest.py` | remove duplicate `MissingArtifactError`; import the one | low |
| `main.py` (18 sites) | ~~**rung 4**: replace the hand-written loop with `run_steps`~~ **SUPERSEDED — do not do this.** Rejected on evidence below; `tolerate=` is declared once in `steps.PIPELINE_TOLERATED` and enforced by two AST tests over all 18 sites. The real gap was **R34**: nothing produced `step_health`, so the report could only print 'Not recorded' — fixed by `SiteRecorder` + `_record_step_site`. | **none** — the rewrite was rejected |
| `backtest_runner.py` (same steps) | same, so the two entry points share one spine | **high** |
| `tests/test_step_spine.py` | **new** — the spine's contract: failure raises, tolerate records, monitor sees every step | none |
| `tests/test_errors_root.py` | **new** — every error re-parents, no duplicate names | none |

**Not changed:** the 17 step *functions* (their bodies are ours and correct); `MAIN_PIPELINE_ORDER`;
the `io_args`/`required_args`/`degrades_without` declarations.

## PART 3 — Ripple analysis, iterated

1. **Does `tolerate=` change today's behaviour?** **Only if used.** With no `tolerate=`, a
   failing step raises instead of being silently skipped. That is a **behaviour change at 18
   sites** and must be done per-group, each group gated by the byte-identical test.
2. **Does it break the byte-identical gate?** No — that gate runs both paths on a fixture and
   compares frames; a step that fails in the fixture would now raise in *both*, which the gate
   would catch as an error, not a mismatch. The gate must be re-run after each group.
3. **Is `run_steps` reachable from `main.py` without dragging in the registry?** Yes — it takes
   an iterable of steps; `main.py` can pass its existing step objects or `ordered_steps()`.
4. **Does deleting `BaseStep` break anything?** Measured: **0 external references**. But the
   rung-1 plan documented it as the "new code" path; that intent moves to the Protocol +
   `FnStep.subsystem`.
5. **Do the 14 client errors get caught differently?** They currently subclass `Exception`, so
   `except Exception` catches them. After re-parenting they *also* subclass `Operator1Error`,
   so both still catch them — **additive**, no behaviour change.
6. **Does the monitor slow the pipeline?** It records a dict entry and two timestamps per step;
   17 steps per frequency. Negligible against the model work.
7. **What about the 5 fetch steps (F28)?** `io_args` already declares them; the spine's monitor
   reports when a step fetched (`missing_io()` non-empty) — one extra counter, no new work.
8. **Does this interact with R21's `failed_steps`?** Yes, deliberately: `failed_steps` is
   per-frequency in the multi-frequency runner; the spine's monitor is per-step in a single
   pass. They compose — the monitor can *populate* the per-frequency field.
9. **Rung 4 is the risky part.** It touches the same 18 sites as F10's parity invariant. The
   parity test (`test_entry_point_parity.py`) must pass after each group, and the two entry
   points must adopt the **same** spine so the divergence cannot reappear.
10. **Does any of this need rules 6–8 (model research)?** **No.** This is arrangement and
    monitoring only — no model's numbers change. The rules apply to the two deferred model
    questions (EVT tail, MP denoising), which stay deferred.

Iterations 2 and 3 found items 9 and 10; iteration 4 found nothing new.

## PART 4 — Execution order (one commit per step, test after each)

| # | step | gate |
|---|---|---|
| 1 | `errors.py` root + re-parent 14 client errors + de-dup the 2 doubled names | `test_errors_root.py`; full client suite |
| 2 | delete `BaseStep`, add `FnStep.subsystem` | `test_feature_processor.py` (0 refs to update) |
| 3 | `run_steps(tolerate=, monitor=)` | `test_step_spine.py`; existing rung-3 gate |
| 4 | `step_monitor.py` + wire into `run_steps` | monitor contract tests |
| 5 | ~~rung 4, group A~~ **NOT DONE, by decision** (rewrite rejected; see the rung-4 note) | — |
| 6 | ~~rung 4, group B~~ **NOT DONE, by decision** | — |
| 5b | **R34 — give `step_health` a producer**: `SiteRecorder` + `_record_step_site` at the existing sites, threaded into `_report_run_outcome` | `tests/test_step_health_producer.py`, 13 tests; the burial guard **proven to fail** on an injected re-indent |
| 7 | `backtest_runner.py` onto the same spine | `test_entry_point_parity.py` + backtest suites |

**Rollback:** every step is its own commit; groups 5–7 are per-site, so a bad group reverts alone.

## PART 5 — What "solid" means here, and what I will NOT claim

* The ABC question is answered by **measurement** (D3): the Protocol works, the ABC is unused,
  so one of them goes. I will not keep three shapes "for safety".
* Progress is measured by **findings that stop recurring**: after this, a silently swallowed
  step failure must be impossible without a named `tolerate=`, and a test counts them.
* **Not claimed:** that this makes the models correct (that is the M/O work, already closed),
  or that rung 4 is risk-free (it is the risky part, hence per-group gating).

## PART 6 — On your last instruction (models that don't do their purpose)

Recorded and applied: the two genuinely-broken-model cases in this repo are the **EVT/GPD tail**
(R17/F32) and **MP denoising** (R10/F33). Both have plans/records, and both are the case you
describe — a model wired to do a job and doing nothing. Your instruction says: if it cannot do
the job even when legitimate, go back to a clearer blueprint and find one that can from the
community. For those two:

* EVT: the blueprint needs a **factor-model-free** use of the fitted tail, or the fit is
  dropped. Donor candidates to research: `arch`'s `arch.univariate` EVT support, `pyextremes`
  (POT/GPD with plotting), and `scipy.stats.genpareto` (already used).
* MP: R10 is now measured as **impossible at that call site** (shape mismatch), so the honest
  options are aggregate-in-correlation-space, drop, or a factor model — three candidates, no
  silent patch.

Those two are **separate plans**, not part of this arrangement plan, because they move numbers.
