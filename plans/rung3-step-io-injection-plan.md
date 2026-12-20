# Rung 3 step 4 gate: making the feature steps reproducible (I/O injection)

**Status:** plan, authored 2026-12-15. Predecessor: `plans/rung3-adoption-measured-plan.md`.
**Trigger:** the byte-identical gate `test_run_steps_is_byte_identical_to_manual_sequencing`
failed, and would not have been trusted had it not.

## PART 0 — Research (donor read at source)

`qlib/data/dataset/processor.py` (microsoft/qlib, read at source). Every `Processor`
subclass is a **pure transform of the `df` it is handed**: `DropnaProcessor`, `DropCol`,
`FilterCol`, `TanhProcess`, `ProcessInf`, `Fillna`, `MinMaxNorm`, `ZScoreNorm`,
`RobustZScoreNorm`, `CSZScoreNorm`, `CSRankNorm`, `CSZFillna`, `HashStockFormat`. Not one
imports a data client. The module's only external call is `D.calendar()` in
`TimeRangeFlt` — an `InstProcessor`, not a `Processor`, and a calendar lookup rather than
a price fetch.

Data acquisition belongs to the **handler** (`DataHandlerLP`), which is constructed with
`instruments`/`start_time`/`end_time` and reads from Qlib's expression engine. The
processor's contract is `__call__(self, df)` — the frame arrives already loaded.

> `NOTE: **The processor could change the content of `df` inplace !!!!! **`
> `User should keep a copy of data outside`

## PART 0.5 — COMPARISON: donor vs our steps, measured at `2af5481`

| | the donor does | ours does | difference | classification |
|---|---|---|---|---|
| Input | frame handed in by handler | frame handed in by caller — **plus the step fetches more** | a step cannot run offline | **defect** |
| Network | zero, in every `Processor` | `yfinance` ×3, `requests` ×1, `feedparser` ×1 — **5 of 17 steps** | processors are not pure | **defect** |
| Live calls per run | n/a | **5 steps fetch** — counted at `socket.socket.connect` | output depends on fetch timing | **defect** |
| Determinism | same input → same output | same input → output varies with fetch timing | the gate flaps | **defect** |

**Measured with `yfinance.download`/`yfinance.Ticker`/`requests.get` instrumented** (first
pass, `2af5481`):

```
NETWORK from compute_cross_asset_signals: 1 call -> yfinance.download(['SPY','XLK',...])
NETWORK from compute_options_signals:     1 call -> yfinance.download(['^VIX','^VIX3M'])
```

**5 of 17 steps fetch, not 2.** The three extra were missed by library-level stubs, because
two are gated by **content** rather than by absence, and one fetches through a library that is
not an HTTP client:

| step | call | why a naive measurement misses it |
|---|---|---|
| `compute_cross_asset_signals` | `yf.download` | none |
| `compute_options_signals` | `yf.Ticker` | none |
| `compute_event_calendar_features` | `yf.Ticker` | only when `ticker` is truthy — and a real run passes ticker |
| `compute_six_proxies` | `requests.get` | only when `market_id == "ch_six"` **and** the profile carries an `isin` |
| `compute_news_sentiment` | `feedparser` (HTTPS) | `feedparser` is not an HTTP client, so a `yfinance`/`requests` stub cannot see it |

> **The measurement took three passes, and each pass found a step the previous one could not
> see.** Pass 1 (yfinance + requests stubs) found 2. Pass 2 (realistic inputs, incl. `yf.Ticker`)
> found 4. Pass 3 counted at `socket.socket.connect` and found the 5th. This is why the
> permanent test counts at the socket layer: a stub only sees the libraries you remembered to
> patch. It is the same class of error as the "non-determinism" I retracted earlier — a
> convenient fixture agreeing with the answer I expected.

**Consequence, measured:** the gate is **flaky**, not wrong —
`EQUAL results over 4 trial pairs: [True, False, False, False]` (only one agreed), differing
column `cross_asset_stress` (`0.218181` vs `0.218246`). It passed CI only because two
consecutive fetches coincided. A gate that passes by luck is a latent hole (rule 9).

## PART 1 — What the defect actually is

Not non-determinism in the arithmetic: `_compute_cross_asset_stress`,
`_compute_sector_dispersion` and `_compute_yield_curve` are pure and were verified
identical on identical inputs. The input itself changes between calls, because
`_fetch_etf_data` calls `yfinance.download(period="2y")` **inside** the step
(`cross_asset_signals.py:139`), and `_fetch_vix_term_structure` / `_fetch_skew_index` do the
same (`options_signals.py:314`, `:368`).

So the pipeline is **not reproducible**, and the gate for step 4 cannot be honestly green.

## PART 2 — The fix: an injection seam (donor-shaped)

Give each I/O-performing step an optional parameter that **substitutes** for its fetch.
`None` (the default) fetches, exactly as today → **production behaviour unchanged**.
Supplied → the step is a pure transform, like every donor processor. The signal
computation downstream of the seam is **shared code**, so both paths are the same
arithmetic and the injection is provably inert.

* `compute_cross_asset_signals(cache, sector, years=2, close_df=None)`
  — `close_df` substitutes `_fetch_etf_data()`.
* `compute_options_signals(cache, ticker, market_id="", options_data=None)`
  — `options_data` (an `OptionsInputs`) substitutes the ticker/expirations/calls/puts/vix/skew
  fetches, and carries `time_to_expiry` so the injected path never reads `datetime.now()`.
* `compute_event_calendar_features(..., earnings_date_override=None)`
  — substitutes `_fetch_earnings_date()`; `NO_EARNINGS_DATE` expresses "looked, found none".
  **Does not by itself make the step reproducible** — it also reads `date.today()`, so a
  deterministic run supplies `reference_date` too, which the gate does.
* `compute_six_proxies(cache, profile, insider_source=None)`
  — substitutes the `requests.get` to SIX; an empty list is a valid supplied value.
* `compute_news_sentiment(..., news_df=None)` — **already existed** in the signature
  ("Pre-fetched news DataFrame (for testing)") and was referenced by nothing. No new
  parameter was needed; it needed declaring and supplying.

`None` as the sentinel is deliberate and matches the donor's idiom (`DataHandlerLP`
`inst_processors=None`): it needs no new module-level constant, and "not supplied" cannot
be confused with "supplied empty" — which is why `NO_EARNINGS_DATE` exists for the one case
where "supplied as nothing" is meaningful.

### Declaration: `FnStep.io_args`

A third category, distinct from the two already declared:

| field | meaning when the name is absent |
|---|---|
| `required_args` | raises — cannot run at all |
| `degrades_without` | runs, silently skips work |
| **`io_args`** | runs, **fetches from the network** |

`io_args` is the declaration that turns "this step does I/O" from a convention into a
checkable property, and it has a consumer (PART 4), so it is not the
declared-but-unread defect (F09/F11/F24).

## PART 3 — Listing (every file and the exact change)

| file | change |
|---|---|
| `operator1/features/cross_asset_signals.py` | `compute_cross_asset_signals(..., close_df=None)`; fetch only when `None` |
| `operator1/features/options_signals.py` | `compute_options_signals(..., options_data=None)`; new `OptionsInputs` payload + `_load_options_inputs(ticker)` as the I/O half |
| `operator1/features/event_calendar.py` | `compute_event_calendar_features(..., earnings_date_override=None)` + `NO_EARNINGS_DATE` sentinel |
| `operator1/features/six_derived_proxies.py` | `compute_six_proxies(..., insider_source=None)`; `_fetch_six_insider_items()` split out of `_compute_insider_proxies` |
| `operator1/features/news_sentiment.py` | **no code change** — its `news_df` seam already existed and was simply undeclared |
| `operator1/features/processor.py` | `FnStep.io_args` + `missing_io()`, and `_supplied_names()` so the three declaration checkers share one rule |
| `operator1/features/steps.py` | `_IO_ARGS` table for the 5 fetching steps, wired into both `build_steps` loops |
| `tests/test_rung3_adoption_blockers.py` | injections in the gate, `_with_injections` helper, socket-level zero-network proof, 5 new declaration tests |
| `plans/rung3-step-io-injection-plan.md` | this file |
| `RESEARCH_STATE.md` | ledger row |

**Not changed:** the 7 `main.py` call sites (they pass none of the new arguments → behaviour
identical), `ordered_steps()` order, `MAIN_PIPELINE_ORDER`.

## PART 4 — Ripple analysis, iterated

1. **Does adding a parameter break the `required_args`/`degrades_without` tests?**
   No: all five new parameters are *optional*, so they belong to neither table. A test now
   asserts a name cannot sit in two tables at once.
2. **Does `is_cache_transformer` still accept these steps?** Yes — first parameter is still
   `cache: pd.DataFrame`.
3. **Does the registry's `kwargs={}` claim change?** No. `io_args` declares *what happens when
   absent*, not a value.
4. **Can `run_steps(provide=...)` supply them?** Yes — it already merges arbitrary keyword
   names into `step.kwargs`, so no driver change was needed.
5. **Do the real call sites supply them accidentally?** No — `main.py` passes `sector=` /
   `ticker=` / `market_id=` only, so the seams stay `None` → live fetch → **production
   behaviour byte-identical**. Verified by parsing every call site.
6. **`build_steps(**{name: value})` cannot supply these** — that route binds *positionally*
   (right for `required_args`, wrong for a 4th signature parameter). `io_args` must go through
   `provide=`/`kwargs=`. Found by a failing test, not by reasoning; documented in the test.
7. **`news_sentiment` is the fifth fetcher, and it already had the seam.** `news_df` existed
   with the docstring "Pre-fetched news DataFrame (for testing). If provided, news fetchers are
   not called" and was referenced by nothing. The fix was to *declare and supply* it, not to
   add a parameter. Verified: supplying it produces 0 socket attempts.
8. **Does the zero-network assertion risk a false pass?** It did, and that is how the 5th step
   was found. A stub on `yfinance`/`requests` cannot see
   `feedparser.parse()`'s own HTTP. The permanent test counts at `socket.socket.connect`,
   which has no such blind spot, and asserts **0** attempts for a fully injected run.
9. **Does `news_df` interact with `degrades_without`?** No overlap: `news_df` is `io_args`,
   while `llm_client`/`symbol`/`market_id` remain `degrades_without`. Asserted.
10. **Does this close step 4?** No. It makes the gate honest and green. Step 4 (switching the
    35 call sites) remains a decision for someone with runnable production data.

Iterations 2 and 3 found items 6–9; iteration 4 found nothing new.

## PART 5 — Verification

1. `ruff check` + `ruff format --check` clean on all touched files.
2. Gate **byte-identical with injected data**, run 3× → 3 passes (it was 1-in-4 before).
3. Zero-network proof at **socket level**: fully injected pipeline → **0** connection attempts;
   dropping `news_df` with `symbol` present → fetchers called (the both-directions control).
4. `tests/test_rung3_adoption_blockers.py`: **24 passed, 0 outbound connections**.
5. `test_rung3 + test_entry_point_parity + test_config_reachability` together: **34 passed**
   (run together, because a suite that passes alone can still fail under another's global
   state).
6. Full suite on CI, not locally.

## PART 6 — Not doing, and why

* Switching the 35 call sites (step 4): still needs runnable production data.
* Rewriting the five fetchers to be fetch-free: they are *declared* now, which is the
  defect-relevant change. Removing their ability to fetch would change production behaviour,
  which this work deliberately does not do.
* A `tests/test_feature_step_io.py` all-in-one file: the assertions live beside the gate they
  protect instead, so a future reader meets the measurement and its guard in one place.
