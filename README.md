# Operator 1

Point-in-time financial analysis pipeline. It reconstructs one company's financial
state from regional filings, derives ~200 quantitative features, runs a cascade of
temporal and scoring models over them, and emits a written report plus a
machine-readable profile.

The **input** side is the strong part: 46 orchestrated sub-stages over filings from
25 markets, 8 accounting standards, strict as-of (point-in-time) joining so a
quarter is never visible before its filing date, and WAF-tolerant wrappers for
exchanges that block plain HTTP clients.

> **Scope note.** The pipeline is a hypothesis generator. It reports forecasts and
> confidence bands; it does not currently grade them against realised outcomes.
> See `plans/ARCHITECTURE-THEORY-AND-ROOT-PROBLEM.md` for a measured account of
> what the system can and cannot verify, and what closing that loop would take.

---

## Quick start

Requires **Python 3.12** (pinned in `.python-version`).

```bash
python3.12 -m venv .venv
source .venv/bin/activate

# Install in stages -- a single install of everything often times out.
pip install --timeout 300 -r requirements/stage1-core.txt
pip install --timeout 300 -r requirements/stage2-ml.txt
pip install --timeout 300 -r requirements/stage3-deeplearning.txt   # ~2 GB (torch)
pip install --timeout 300 -r requirements/stage4-wrappers.txt

cp .env.example .env        # then fill in at least one LLM key
```

Run an analysis:

```bash
python main.py --market us_sec_edgar --company AAPL
```

Open the dashboard:

```bash
scripts/start-dashboard.sh            # detached, http://127.0.0.1:8080
scripts/start-dashboard.sh status
scripts/start-dashboard.sh stop
scripts/start-dashboard.sh foreground # run in this terminal
```

Full platform instructions, Windows notes and troubleshooting:
**[HOW-TO-RUN.md](HOW-TO-RUN.md)**.

---

## Entry points

| Command | Purpose |
|---|---|
| `python main.py` | The pipeline. `--list-markets`, `--list-regions`, `--list-macro` to explore options |
| `python dashboard.py` | NiceGUI dashboard (normally started via `scripts/start-dashboard.sh`) |
| `python run.py` | Interactive launcher for a single analysis |
| `python backtest_runner.py` | One pipeline stage against a fixed end date; writes `state_*.pkl` checkpoints |
| `python run_backtest_staged.py` | Runs `backtest_runner.py` sub-stage by sub-stage with resumable progress |
| `python run_lean_backtest.py` | Low-memory staged run for constrained machines |
| `python -m operator1.monitoring.kaggle_runner` | Push a run to Kaggle (used by the dashboard's Kaggle Mode) |
| `python -m operator1.monitoring.health_check` | Probe every market wrapper and report which are reachable (`--quick`, `--market <id>`, `--json`) |
| `python main.py --score` | **Close the prediction loop**: fetch realised outcomes for predictions whose target date has passed, then print accuracy metrics |
| `python main.py --score-report` | Print accuracy metrics from the ledger without fetching anything (offline-safe) |

---

## Configuration

Everything configurable lives in `config/` and is loaded through
`operator1/config_loader.py`:

| File | Controls |
|---|---|
| `global_config.yml` | Timeouts, retry budgets, frequency-pipeline mode, entity-discovery limits |
| `scoring_weights.yml` | Weights for every scoring model (also editable from the dashboard) |
| `survival_hierarchy.yml` | Survival tier weights and trigger presets |
| `canonical_fields.yml`, `field_registry.yml` | Canonical field names per accounting standard |
| `frequency_separator.yml` | Frequency-detection and disaggregation parameters |
| `sector_reference_ranges.yml` | Cross-sectional sector percentiles for health scoring |
| `llm_system_prompts.yml` | System prompts for each LLM call site |
| `market_benchmarks.yml` | Benchmark index per market (for beta) |

Secrets go in `.env` (see `.env.example` for every supported key). Multi-key
rotation is supported: set `OPENROUTER_API_KEY=key1,key2,key3` or use numbered
variants such as `OPENROUTER_API_KEY_1`.

---

## Repository layout

```
operator1/
  clients/       market wrappers (one module per exchange) + LLM clients
  steps/         ingestion, entity discovery, cache building
  features/      derived variables (cache: ~20 cols in -> ~220 cols out)
  analysis/      survival, health scoring, adaptive calibration
  models/        forecasting, Monte Carlo, conformal, regime detection
  hedge_fund/    fundamental scoring + position signal
  stages/        the 46 sub-stage orchestration registry
  report/        markdown / PDF / HTML rendering
  monitoring/    health checks, wrapper probes, Kaggle runner, run control
config/          YAML configuration (see table above)
tests/           pytest suite (98 files); live-network tests are opt-in
plans/           design documents and per-layer reference maps
scripts/         dashboard launcher, OCR batch tools
```

---

## Testing

```bash
pytest                      # unit + integration; live-network tests skipped
pytest -m network           # only the tests that call live endpoints
pytest --run-network        # same, via flag
pytest tests/test_phase6_forecasting.py -q
```

Live tests are excluded by default because they depend on third-party exchange
endpoints and take minutes. Everything else is expected to pass offline.

---

## Linting

```bash
ruff check .          # lint
ruff check --fix .    # apply safe autofixes
ruff format .         # format
```

Configuration lives in `pyproject.toml`. Rules that would require rewriting
intentional designs (notably `BLE001` around graceful degradation) are documented
there as deferred rather than silently disabled.

---

## Licence

No licence file is currently included, which means all rights are reserved by
default. If this project is meant to be reused, add a `LICENSE` file (MIT and
Apache-2.0 are the usual choices) and reference it here.
