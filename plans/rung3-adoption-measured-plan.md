# Plan: Rung 3 — what is actually adoptable, measured

*2026-12-14. Rules 6 + 8. The plan document `qlib-structure-round3-plan.md` PART 9 scoped rung 3
as "adopt `ordered_steps` at 35 call sites". This measures what that would do.*

## PART 0 — Research (donor read at source)

**Donor: Qlib `workflow` + `utils/mod.py`.** Qlib's step/record execution is config-driven:
`init_instance_by_config` resolves `(class, kwargs)` from a config dict and calls
`klass(**cls_kwargs, **try_kwargs, **kwargs)` (`utils/mod.py:237-243`). Every argument is **data
in a config**, never a Python local — which is precisely why Qlib can drive a pipeline generically
and we cannot yet.

Our port so far: `processor.FnStep` / `run_steps` (`processor.py:113,199`) and
`steps.ordered_steps` (`steps.py:175`). `run_steps` is order-explicit by design — its docstring:
*"The caller supplies the order; this function does not sort, because a wrong order is a bug, not
a preference."*

## PART 0.5 — COMPARISON: donor mechanism vs our registry, at `cb256c4`

| Aspect | Qlib | Ours now | Difference | Classification |
|---|---|---|---|---|
| Order declaration | config `segments` / record `depend_cls` | `MAIN_PIPELINE_ORDER` (declared) + `ordered_steps()` | Equivalent. **Already done** and tested (`test_main_pipeline_order_matches_main_py`) | **DONE** |
| Per-step arguments | `kwargs` from config, always data | `FnStep(kwargs={})` for **all 17 steps**, while the real call sites pass 1–4 per-run Python locals | **The blocker.** The registry claims cache-only; reality is not | **DEFECT (in the registry, not the call sites)** |
| Divergence detection | n/a (one sequence) | `test_entry_point_parity.py`, 4 tests, passing; the one inversion is **declared with a reason** | Better than Qlib for our purpose: the divergence is named, bounded, and would fail if it widened | **CORRECT** |
| Coupling risk | low (config) | **high**: arguments are locals like `target_profile`, `llm_client`, `_peer_caches`, `_seg_result` | Adopting `ordered_steps` at real call sites requires threading all of them through kwargs | **BLOCKER** |

## PART 1 — The measurement that reframes rung 3

I ran every registered step through the registry path (`step.apply(cache)`) on a synthetic cache:

```
run through the registry: 14 OK, 3 TypeError, 0 other-error

BROKEN (required positional args the registry cannot supply):
   compute_options_signals    missing 1 required positional argument: 'ticker'
   compute_six_proxies        missing 1 required positional argument: 'profile'
   compute_product_metrics    missing 1 required positional argument: 'segment_result'
```

And the real call sites confirm the shape:

```
main.py:2386             compute_peer_ranking(cache, linked_caches=_peer_caches if ...)
main.py:2414             compute_news_sentiment(cache, llm_client=llm_client, symbol=ticker, ...)
main.py:1422             compute_six_proxies(cache, target_profile)
backtest_runner.py:1418  compute_peer_ranking(cache, linked_caches=_peer_caches if ...)
```

**[V] Therefore: "adopt `ordered_steps` at 35 call sites" is not a refactor — it is a pipeline
break.** Three steps raise `TypeError` immediately, and the others only appear to work because
their optional arguments default to `None`, silently dropping the real inputs
(`compute_news_sentiment` "succeeded" while printing *"No symbol for sentiment -- skipping news
fetch"*; `compute_peer_ranking` "succeeded" with *"No linked entity caches available"*).

That last point is the more dangerous half: **11 steps would run with silently absent inputs and
report success.** That is the same defect class as every model bug found in this sweep — a
computation that proceeds without the data it needs and does not say so.

## PART 2 — What rung 3 can therefore be

**[D] Do NOT adopt `ordered_steps` at the call sites.** The plan's own PART 9 narrowed rung 3 to
*"make the sequence shared and tested"* and paused at *"have both entry points consume the same
declaration"*. This measurement says the second half needs the registry to carry real arguments
first — otherwise it trades a cosmetic divergence for three runtime failures and eleven silent
input drops.

**[D] The valuable, safe deliverable is already in place** and this plan certifies it:

1. `MAIN_PIPELINE_ORDER` — one declaration, tested against `main.py`'s actual order.
2. `test_entry_point_parity.py` — 4 tests: same steps, divergence must be declared, exemptions
   must still hold, declared order must match reality. **All passing.**
3. The single inversion (`peer_ranking`/`news_sentiment`) is **declared with a measured reason**
   (disjoint read/write sets).

So "the two paths' effective orders are equal by construction" is **partly** achieved: equal
where it matters, and *provably* divergent only where declared. The remaining gap is not order —
it is argument plumbing.

## PART 3 — Listing: what makes full adoption possible later

| # | File | Change | Why it is needed |
|---|---|---|---|
| 1 | `features/steps.py` | Give the registry a way to carry **required** arguments: a `required_args` declaration per step, and `ordered_steps(**overrides)` raising at build time when one is missing | Turns today's silent `kwargs={}` into an explicit contract, so a step cannot be registered as cache-only while it needs `profile` |
| 2 | `features/processor.py::run_steps` | Accept a `provide: dict[str, dict[str, Any]]` mapping step → kwargs, mirroring Qlib's `cls_kwargs` | The donor's mechanism for per-step data |
| 3 | `features/steps.py` | A test asserting **every** registered step runs to completion on a minimal cache, or declares `required_args` | Catches the 3-and-11 split mechanically instead of by a manual probe |
| 4 | `main.py`, `backtest_runner.py` | Adopt `run_steps` **once steps 1–3 are green** | The actual rung 3, gated on byte-identical output |

## PART 4 — Ripple analysis (iterated)

**Pass 1 — is the current state safe?** `[V]` Yes. Nothing calls `ordered_steps` in production
(`grep -c ordered_steps main.py backtest_runner.py` → `0` both). So the registry is an unused
seam — correctly reported as such by the plan — and no runtime path depends on it.

**Pass 2 — does the *shape* of the divergence matter now?** `[V]` No: verified disjoint read/write
sets, and the inversion is declared. So there is no live parity bug.

**Pass 3 — what breaks if someone adopts it tomorrow?** `[V]` Three `TypeError`s and eleven silent
input drops. This plan's real product is preventing that, and a test proposal to make it
impossible.

**Pass 4 — is a `required_args` declaration worth the change?** `[D]` Yes, and cheaply: it makes
the 3/11 split explicit at registration time. Without it, the registry's `kwargs={}` is a claim
that is false for 3 steps and misleading for 11.

**Pass 5 — anything new?** `[V]` `run_steps` already returns `(frame, results)` and reads
`step._captured`, so the result-bearing steps have a seam. The missing piece is *input*, not
output.

## PART 5 — Verification
```bash
.venv/bin/python -m pytest tests/test_entry_point_parity.py tests/test_feature_steps.py -q
ruff check . && ruff format --check .
```
Acceptance for **this** plan (which delivers certification + the safety test, not adoption):
1. The 14/3 split is recorded as a test, so a future "adopt ordered_steps" attempt fails loudly
   on the three steps rather than corrupting a run.
2. The parity tests still pass.
3. The ledger states plainly that rung 3 adoption is **blocked on argument plumbing**, not on
   order.

## PART 6 — Not doing, and why
- **Not adopting `ordered_steps` at the 35 call sites.** Measured: 3 `TypeError`s + 11 silent
  input drops. The finding is the deliverable.
- **Not rewriting the registry to config-driven construction** (Qlib's actual model). That is a
  re-architecture of how every step receives data, and the measured benefit today is nil because
  the divergence is already declared and harmless.
- **Not removing `ordered_steps`.** It is the right seam; it simply needs input plumbing before it
  can be used.