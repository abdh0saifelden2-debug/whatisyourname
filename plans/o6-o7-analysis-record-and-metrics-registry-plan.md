# Plan: O6/O7 — a metric registry and Qlib's declare-then-verify record contract

*2026-12-13. Research → list → plan → implement, per the standing rule.*

## PART 0 — Research (donor read at source)

**Donor: `microsoft/qlib/workflow/record_temp.py` (700 lines), `workflow/recorder.py`
(538 lines).** Two structures, read in full:

### The contract: `RecordTemp` (`:29`)

```python
class RecordTemp:
    artifact_path = None  # where outputs live
    depend_cls = None  # which record must exist first

    @classmethod
    def get_path(cls, path=None): ...  # artifact_path/path
    def save(self, **kwargs): ...  # recorder.save_objects(get_path())
    def generate(self, **kwargs):
        raise NotImplementedError

    def load(self, name, parents=True, *, trusted=False): ...  # walks depend_cls
    def list(self) -> list[str]:
        return []  # DECLARES the artifacts it produces

    def check(self, include_self=False, parents=True):
        if include_self:
            for item in self.list():
                if self.get_path(item) not in dir - artifacts:
                    raise FileNotFoundError
        if parents and self.depend_cls is not None:
            with class_casting(self, self.depend_cls):
                self.check(include_self=True)
```

### The orchestration: `ACRecordTemp.generate` (`:226-247`)

```python
if self.skip_existing:
    try:
        self.check(include_self=True, parents=False)
    except FileNotFoundError:
        pass  # go generate
    else:
        return  # already done, skip
try:
    self.check()  # PARENTS must exist
except FileNotFoundError:
    logger.warning("The dependent data does not exists. Generation skipped.")
    return
artifact_dict = self._generate(...)
if isinstance(artifact_dict, dict):
    self.save(**artifact_dict)
return artifact_dict
```

**The operative idea.** `list()` is a *declaration* and `check()` *enforces* it. A
record that declares `["ic.pkl", "ric.pkl"]` and does not produce them raises
`FileNotFoundError` rather than returning a silently-empty result. That is the
structural cure for this repo's most-repeated defect: F09 (triage consumed by nothing),
F11 (`SegmentPlan` with zero consumers), F24 (draws seam built but unwired),
`n_real_obs` (computed, never consumed), `_TRIAGE_TABLE` (unvalidatable because
nothing read it).

Second idea worth taking: **`depend_cls` makes ordering a declared fact.** You cannot
run `PortAnaRecord` before `SignalRecord` and get a quietly-wrong number.

**Deliberately rejected:** `load(parents=True)` with `class_casting`, and the whole
`recorder` abstraction (mlflow-backed artifact store). We have `cache/` + JSONL
ledgers; porting an artifact store would add a dependency and a second source of truth.
**We take the contract, not the storage.**

### `contrib/evaluate.py:risk_analysis` — the metric-registry precedent

Already adopted for O1. Its lesson for O6: **one function owns the metric definitions,
and the convention (`mode`) is a parameter** — so a caller cannot accidentally get a
different formula by computing the number somewhere else.

## PART 1 — What is actually wrong here (measured, not assumed)

`[V]` Analysis artifacts are produced and written with **no declared contract**:

| Surface | Where | Declares its outputs? |
|---|---|---|
| `pl.summarise(scored)` | `prediction_ledger.py:1057` | no |
| `pl.render_report_markdown(report)` | `:1124` | no |
| `pl.snapshot(report, path)` | history JSONL | no |
| writer: `write_report` | `score_runs.py:395-410` | writes 3 files, declares nothing |

`[V]` So if `snapshot` silently stops being called, or `metrics_md` write is dropped
from a refactor, **nothing fails** — the same defect class, in the reporting layer.
And there is no way to assert "this analysis produced what it claims to produce".

`[V]` Metric naming also drifts across layers, which is exactly what a registry
prevents:
- ledger: `ic_mean`, `ic_std`, `icir`
- Qlib: `IC`, `ICIR`
- report/profile: `sharpe_ratio`, `max_drawdown`, `return_annualized`
- `evaluation_charts`: `rank_ic_series`

## PART 2 — Listing

| # | File | Change |
|---|---|---|
| 1 | `operator1/monitoring/analysis_record.py` (new) | `AnalysisRecord` porting `RecordTemp`'s contract: `artifact_path`, `depend_cls`, `list()`, `check()`, `generate()`/`_generate()`, `save()`. Storage is a plain directory, not a recorder. |
| 2 | `operator1/monitoring/metrics_registry.py` (new) | `MetricSpec` (name, unit, description, kind, requires) + `REGISTRY` + `describe(name)`; the single vocabulary for analysis metrics. |
| 3 | `operator1/monitoring/prediction_ledger.py` | `LedgerReportRecord(AnalysisRecord)` subclass declaring `metrics.json`, `metrics.md`, `prediction_metrics_history.jsonl` via `list()`, with `_generate` doing what `write_report` does today. |
| 4 | `operator1/monitoring/score_runs.py` | `write_report` delegates to the record; `FileNotFoundError` from `check()` surfaces instead of silently writing partial output. |
| 5 | `tests/test_analysis_record.py` (new) | The contract tests: a record that fails to produce a declared artifact **must raise**; a missing parent **must refuse**; `skip_existing` semantics. |
| 6 | `tests/test_metrics_registry.py` (new) | Every metric `summarise` emits has a registry entry; no duplicate names with conflicting units. |
| 7 | `plans/output-reporting-expert-research.md` | O6/O7 marked done, with the rejected-parts rationale. |

## PART 3 — Ripple analysis (iterated)

**Pass 1 — who calls `write_report`.** `[V]` `score_runs.main` (`--report`) and
`score_runs` module entry. Also referenced by tests. A delegation keeps the signature
and return value identical, so callers are unaffected.

**Pass 2 — does the new `check()` break existing runs?** `[V]` Today `write_report`
writes 3 files unconditionally. If a filesystem error occurs mid-way it raises and
propagates (no try/except). So adding a post-write `check(include_self=True)` can only
turn a *silently incomplete* write into a loud failure — it cannot break a run that
currently succeeds. **Verified claim, not assumed:** all three writes are unguarded
today (lines 402-410), so any failure already propagates.

**Pass 3 — the ledger's `summarise` is also called by `dashboard.py`?**
`[V]` grep shows `pl.summarise(scored)` only at `score_runs.py:395`; dashboard reads the
*written* metrics JSON. So the record wrapper does not intrude on the dashboard path.

**Pass 4 — metric registry coverage.** `[V]` `summarise` emits keys: `generated_at`,
`n_scored`, `note`, `overall`, `by_horizon`, `by_model`, `by_n_real_obs`,
`size_stratified_coverage`, `prediction_autocorrelation`, `information_coefficient`,
`prediction_turnover`, `cross_sectional_ic`, plus a `support` block from
`n-real-obs-gating-plan.md`. The registry must cover the *metric* names inside
`_bucket` (`mae`, `rmse`, `coverage`, `mean_width`, `winkler_score`, `hit_rate`,
`coverage_width_criterion`, `n_scored`, `n_measured`, ...) — not the top-level dict keys.
**New finding:** `_bucket`'s key set is the real vocabulary and it is not enumerated
anywhere. A test must derive it from a real `_bucket` call rather than from a
hand-written list, or the registry will drift from reality on day one.

**Pass 5 — naming drift.** `[D]` Do **not** rename published keys. Add a registry with
`qlib_name` as an alias field, so a future consumer can map at the render boundary
without breaking anyone. Renaming `sharpe_ratio` → `information_ratio` in the report
would break the dashboard for cosmetics.

**Pass 6 — did anything new appear?** `[V]` `evaluation_charts.build_charts` and
`model_run_log.summarise` are *other* analysis producers with the same missing contract.
**Deferred, not skipped**: the plan's ordering puts O6/O7 first so those two can adopt
the contract afterwards rather than being retrofitted twice. Recorded.

## PART 4 — Verification
```bash
.venv/bin/python -m pytest tests/test_analysis_record.py tests/test_metrics_registry.py -q
.venv/bin/python -m pytest tests/test_prediction_ledger.py tests/test_prediction_turnover.py -q
ruff check . && ruff format --check .
```
Acceptance:
1. An `AnalysisRecord` that declares N artifacts and produces N−1 **raises** `FileNotFoundError`.
2. A record whose `depend_cls` artifacts are absent **refuses to generate** and says so.
3. `skip_existing=True` on a complete record skips; on an incomplete one, regenerates.
4. `write_report` still writes the same three files and returns the same report dict.
5. Every metric name `_bucket` actually returns has a registry entry — with the list
   **derived from a live call**, not typed by hand.
6. No published key is renamed.

## PART 5 — Not doing
- No artifact store, no mlflow, no `load(parents=True)` with `class_casting` (PART 0).
- No renames of published metric keys (Pass 5).
- No retrofit of `evaluation_charts` / `model_run_log` in this change (Pass 6).