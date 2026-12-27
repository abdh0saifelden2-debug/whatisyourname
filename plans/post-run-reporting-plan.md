# Plan: post-run reporting — port Qlib's record-method shape

*2026-12-13. Rules 6 + 8: research → **comparison** → list → plan → implement.*

## PART 0 — Research (donor read at source)

**Donor: `microsoft/qlib` `workflow/record_temp.py` (700 lines).** Qlib's reporting is not a
template — it is a **record hierarchy**, and each record has a `generate()` that produces
artifacts and *immediately reports them*. Read at source:

| Qlib record | `artifact_path` | `depend_cls` | What its `generate()` emits |
|---|---|---|---|
| `SignalRecord` :168 | — | — | `pred.pkl`, `label.pkl`; logs the model class, `pprint`s `pred.head(5)` |
| `SigAnaRecord` :302 | `sig_analysis` | `SignalRecord` | `ic.pkl`, `ric.pkl`; metrics `IC`, `ICIR`, `Rank IC`, `Rank ICIR`, optional long-short Ann Return/Sharpe; `log_metrics` + `pprint(metrics)` |
| `HFSignalRecord` :255 | `hg_sig_analysis` | `SignalRecord` | `ic`, `ric`, `long_pre`, `short_pre`, `Long-Short Average Return`, `…Sharpe`; saves 6 artifacts + `pprint` |
| `PortAnaRecord` :365 | `portfolio_analysis` | `SignalRecord` | `report_normal_*.pkl`, `positions_normal_*.pkl`, `port_analysis_*.pkl`, `indicator_analysis_*.pkl`; per analysis-frequency it computes `risk_analysis` for benchmark / excess-without-cost / excess-with-cost, calls `recorder.log_metrics(**{f"{freq}.{k}": v})`, and **`pprint`s each block separately** |

### The three structural ideas, separated

1. **`list()` declares the artifacts; `check()` enforces them.** Already ported (O7) — our
   `analysis_record.py` implements exactly this contract.
2. **Every record declares `artifact_path` + `depend_cls`.** A record cannot run before its
   input exists, so a report is never generated from missing data.
3. **`log_metrics(**flat_dict)` is the single reporting verb, and it runs *inside* `generate()`.**
   A record cannot produce artifacts without also emitting its metrics — reporting is not a
   second pass someone may forget. The printing is deliberately **grouped by block**, with a
   named header per block (`pprint(f"The following are analysis results of the excess return
   with cost({freq}).")`), so a reader knows which frequency and which variant each number
   belongs to.

**[V] Qlib has no "one big end-of-run report" template.** It has N records, each emitting a
labelled metric block with its declared artifacts. That is the donor's answer to the question
"how should a completed run report itself".

## PART 0.5 — COMPARISON: donor vs our code at `051d16a`

| Aspect | Qlib | Ours, now | Difference | Classification |
|---|---|---|---|---|
| Artifact declaration | `list()` per record, enforced by `check()` | `analysis_record.py` does this for the **ledger report only** | Contract exists, one adopter | **PARTIAL — ported at O7, not applied to the run report** |
| Metrics emission | `log_metrics(**flat)` **inside** `generate()` | `profile` dict built across ~1500 lines of `main.py`, rendered once at the end by `generate_report` | We accumulate first and report last, so a section can be built and never surface | **DIFFERENT SHAPE — ours is not obviously worse, but nothing proves every section is emitted** |
| Grouped, labelled blocks | `pprint` header per block, per frequency | `report_generator.py` is 270 KB / ~5200 lines; sections are numbered headings | Similar intent, far larger surface | **EQUIVALENT in intent** |
| **Run-completion summary** | each record reports its own metrics; the *set* of artifacts in `list()` is the record of what ran | `run_done` telemetry carries **only `message="exit 0"`** | Measured: `stage_events.emit("run_done", message="exit 0")`. No counts, no per-stage timing, no model inventory, no artifact list. | **MISSING — the actual gap** |
| Artifact inventory | `list()` per record → the set of declared artifacts *is* the run manifest | 27 distinct files written across the codebase; **no single manifest of what this run produced** | A reader cannot tell which artifacts a given run wrote without `ls -lt` and guesswork | **MISSING** |
| Per-stage outcome | `depend_cls` failure is logged and generation skipped | `stage_events` tracks `step_start` / `substage_done` / `substage_failed` in `current.json` | Activity is tracked, but **not summarised into the final report** | **MISSING (roll-up)** |

**What the comparison changes about the plan.** It would be easy to write "add a big summary
template". The donor says the opposite: reporting should be **per-record, declared, and emitted
at generation time**, with a roll-up being nothing more than the union of the records' own
declarations. So the plan does three small things in the donor's shape rather than inventing a
monolithic report:

1. an **artifact manifest** — the run's `list()`, in the donor's sense: what this run produced;
2. a **run summary block** with per-stage timing and outcome, rolled up from what
   `stage_events` already records (no new instrumentation);
3. **completeness checking** — every declared section either appears in the profile with
   content or is reported as absent-with-a-reason, the `list()`/`check()` discipline applied to
   the report itself.

## PART 1 — The gap, measured

**27 distinct artifact filenames** are written across `main.py`, `operator1/report/*` and
`operator1/monitoring/*`:

```
company_profile.json  conflict_risk.png  current.json  data_quality_report.json
estimation_coverage.json  financial_health.png  interactive_dashboard.html  kaggle.json
last_published.json  last_push.json  last_test_run.json  pipeline_run.md
predicted_candles_month.png  predicted_ohlc_{week,month,year}.png  prediction_metrics.{json,md}
price_candlestick.png  price_history.png  report.html  result.json  sentiment.png
survival_timeline.png  tearsheet.html  triage_card.md  volatility.png
```

and `run_done` carries `message="exit 0"` — **zero** of the 27, and no counts. Meanwhile
`stage_events` *already* records `step_start`, `substage_done`, `substage_failed` with elapsed
times (its own docstring: `substage_done → last_event, elapsed`). So the information exists and
is simply not rolled up.

## PART 2 — Listing

| # | File | Change |
|---|---|---|
| 1 | `operator1/report/run_manifest.py` (new) | `RunManifest`: the donor's `list()`/`check()` applied to a whole run. Declares expected artifacts by stage, records which were produced with size and mtime, and reports declared-but-missing as **failures**, not silence. |
| 2 | `operator1/report/run_manifest.py` | `build_run_summary(...)` — rolls up `stage_events.read_events()` into per-stage elapsed/outcome, plus the manifest, plus counts. Pure function over data that already exists. |
| 3 | `main.py` | At the end of a successful run, emit the summary: log it and write `run_summary.md` beside the other artifacts. On failure, still write it (the manifest is most useful when a run dies partway). |
| 4 | `operator1/monitoring/stage_events.py` | `run_done` / `run_failed` carry `n_artifacts`, `artifacts_missing`, `stage_count`, `elapsed_s` — the roll-up, so the dashboard can show it without parsing the markdown. |
| 5 | `operator1/report/profile_schema.py` | Add a `check_profile_sections(profile)` helper: every key declared in the schema is present, and each is either populated or explicitly `{"available": False}` **with a reason**. |
| 6 | `tests/test_run_manifest.py` (new) | Manifest declares/enforces; a missing declared artifact is reported as missing not ignored; the summary rolls up stage timing from real events; `run_done` payload carries the counts; profile-section completeness passes on a real profile shape. |

## PART 3 — Ripple analysis (iterated)

**Pass 1 — who writes the artifacts.** `[V]` `main.py`, `report_generator.py`,
`monitoring/score_runs.py`, `monitoring/kaggle_*`, `analysis/prediction_log.py`. The manifest
does not move any of them; it **reads** what they produced. So no artifact path changes and no
consumer breaks.

**Pass 2 — is the manifest a second source of truth?** `[V]` It must not be. It is derived by
**observing the filesystem after the run**, not by tracking writes — so it cannot disagree with
reality, only report it. That is the key design choice and a test asserts a manifest built from
a directory reflects a file added out of band.

**Pass 3 — failure path.** `[V]` `main.py`'s `finally:` block already emits `run_failed`. The
summary must be written there too: on a partial run the manifest is *more* informative, and a
reader needs "what did we get before it died". Guarded so a manifest failure cannot mask the
original exception.

**Pass 4 — existing consumers of `run_done`.** `[V]` `dashboard.py` reads `current.json` for
status; adding fields is additive. `read_events(limit)` returns dicts, so extra keys are
ignored by existing readers.

**Pass 5 — schema completeness.** `[V]` `profile_schema.py` lists 28 top-level keys. Some are
produced by `main.py` directly (e.g. `graph_risk`, `pid_controller`), not by
`profile_builder`. So the check must run **after** the merges in `main.py`, not inside the
builder — else it would report false absences.

**Pass 6 — anything new?** `[V]` 27 artifacts is the count from a grep of literals; the manifest
declares them per stage rather than as one flat list, so a partial run reports the stage where it
stopped. No new dependency: `run_manifest.py` uses `pathlib` and the existing `stage_events`.

## PART 4 — Verification
```bash
.venv/bin/python -m pytest tests/test_run_manifest.py -q
.venv/bin/python -m pytest tests/test_phase7_report.py tests/test_dashboard.py -q 2>/dev/null || true
ruff check . && ruff format --check .
```
Acceptance:
1. A manifest built from a directory lists exactly the files present, with sizes; a file created
   afterwards appears on rebuild (no cached truth).
2. A **declared-but-absent** artifact is reported as missing by name — never silently dropped.
3. The summary's per-stage elapsed times come from real `stage_events` records, not estimates.
4. `run_done` carries `n_artifacts` / `artifacts_missing` / `stage_count` / `elapsed_s`.
5. A partial run (simulated failure) still writes a summary naming what was produced.
6. `check_profile_sections` reports a missing key as a failure and accepts `{"available": False,
   "error": ...}` as a legitimate, disclosed absence.

## PART 5 — Not doing
- Not replacing `report_generator.py` (270 KB, working, and the section headings already group
  by block like Qlib's `pprint` headers). The gap is the **run-level** roll-up, not the report.
- Not adopting Qlib's mlflow `recorder` (established at O7: we have `cache/` + JSONL).
- Not printing metrics from inside every model (Qlib's `log_metrics`-in-`generate`). Our models
  already return `ModelMetrics` and `model_run_log` records them; a second emission path would
  duplicate a working one.