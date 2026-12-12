# Changelog

Notable changes to Operator 1. Dates are ISO (`YYYY-MM-DD`).

## [Unreleased]

### Added
- **Prediction loop closed.** `python main.py --score` fetches realised outcomes
  for predictions whose target date has passed and prints accuracy metrics;
  `--score-report` prints metrics offline. `main.py` now also appends to the
  durable ledger, so normal foreground runs are scoreable — previously only
  `backtest_runner.py` wrote ledger entries, and `score_runs` had no invocation
  path anywhere, so no accuracy metric could ever be produced. `make score` /
  `make score-report` wrap both.
- `pyproject.toml` as the single source of tool configuration (ruff, pytest).
  Ruff previously ran with its full default rule set and no project standard,
  which produced ~5,900 findings with no agreed target.
- `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `.editorconfig`, `Makefile`
  and `.pre-commit-config.yaml`.
- `.gitignore` now covers `.ruff_cache/`, Kaggle credentials, parquet snapshots,
  logs and pickles.

### Fixed
- `stages/runner.py`, `stages/stage2_freq_pipeline.py`: `callable` (the builtin
  function) was used as a type annotation in five places. Replaced with
  `Callable[[PipelineState], None]`, which is what the registry actually holds
  (`func(state)` is the call convention).
- `models/dtw_analogs.py`: the name `candidates` was bound first to a
  `list[str]` and later to a `list[tuple[float, int, int]]` inside one function,
  which type checkers correctly flagged and which invited a future bug where a
  string reaches the tuple unpack. The string list is now `_default_variables`.
- `monitoring/score_runs.py`: `write_report` wrote metrics to a hardcoded
  `cache/` path regardless of where the ledger lived, so a run using
  `--output-dir` scattered its artifacts. Metrics are now written beside the
  ledger.
- `stages/runner.py`: `_matches_stage` returned `True`/`False` through three
  separate branches; collapsed to one expression (behaviour identical, verified
  against six cases).
- `entity_discovery`: removed a permanently-dead `if False and ...` branch whose
  comment claimed the 3-call strategy was in use. Behaviour is unchanged; the
  comment now matches the code.
- `us_edgar`: `raise ... from None` inside `except ImportError`, so the message
  is not buried under a chained traceback.
- `six_derived_proxies`: replaced a tautological ternary
  (`x.year if m <= 3 else x.year`) with `x.year`.
- `run_backtest_staged`, `run_lean_backtest`: `subprocess.run(..., check=False)`
  made explicit; both call sites read the return code deliberately.
- `dashboard`: removed a no-op bare expression left over from a refactor.
- `tests/conftest.py`: `@pytest.mark.network` is now actually honoured. Several
  suites were documented as "skipped by default" but reached live exchange
  endpoints and failed on flaky networks.

### Changed
- `requirements.txt` is now the union of `requirements/stage*.txt`. Seven packages
  imported by real code (`akshare`, `pdfplumber`, `camelot-py`, `python-doctr`,
  `xbrl-filings-api`, `ripser`, `kaggle`) were missing, so
  `pip install -r requirements.txt` produced a broken install.

### Removed
- Nested duplicate repository `whatisyourname-main/` (469 files, 31 MB), an
  accidental commit of a stale checkout. It contained no content absent from the
  root tree; the six uncommitted UTF-8 fixes it held were ported to root first.

---

## Earlier history

The project was developed without a changelog. Design decisions, per-layer
reference maps and the reasoning behind each fix live in `plans/`:

- `plans/ARCHITECTURE-THEORY-AND-ROOT-PROBLEM.md` — measured account of how the
  pipeline works and what it cannot currently verify.
- `plans/analysis-models-map.md` — every analytical module, its inputs/outputs.
- `plans/complete-data-flow-and-model-contract-map.md` — end-to-end data flow.
- `plans/middleware-status-review.md`, `plans/wrappers-status-review.md` — status
  of the data layer.
- `plans/fix-*.md`, `plans/fix-guide-*.md` — individual defect write-ups.
