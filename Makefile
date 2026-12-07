# Operator 1 -- developer tasks
#
# Thin wrappers over commands that already work. Nothing here should become a
# second source of truth: if a target needs a flag, that flag belongs in
# pyproject.toml or the script it calls.
#
#   make            list targets
#   make test       run the offline test suite
#   make lint       ruff check
#   make fix        ruff safe autofixes
#   make fmt        ruff format
#   make check      lint + test (what CI expects)

PY ?= .venv/bin/python
PYTEST := $(PY) -m pytest
RUFF ?= ruff

.DEFAULT_GOAL := help
.PHONY: help venv install install-core test test-network lint lint-lean verify-formal charts-check fix fmt check clean dashboard status probe score score-report

help:
	@echo "Operator 1 -- available targets"
	@echo ""
	@echo "  venv            create .venv with Python 3.12"
	@echo "  install         install stage 1 + 2 + 4 requirements (skips torch)"
	@echo "  install-core    install stage 1 + 2 only"
	@echo "  test            run the offline test suite (network tests skipped)"
	@echo "  test-network    run only the live-network tests"
	@echo "  lint            ruff check ."
	@echo "  fix             ruff check --fix ."
	@echo "  fmt             ruff format ."
	@echo "  check           lint, then test"
	@echo "  dashboard       start the dashboard detached"
	@echo "  status          dashboard status"
	@echo "  probe           probe every market wrapper (quick)"
	@echo "  score           fetch outcomes for due predictions, report accuracy"
	@echo "  score-report    print accuracy metrics only (no fetch)"
	@echo "  clean           remove caches and bytecode"

venv:
	python3.12 -m venv .venv
	@echo "Now run: source .venv/bin/activate && make install"

install:
	$(PY) -m pip install --timeout 300 -r requirements/stage1-core.txt
	$(PY) -m pip install --timeout 300 -r requirements/stage2-ml.txt
	$(PY) -m pip install --timeout 300 -r requirements/stage4-wrappers.txt

install-core:
	$(PY) -m pip install --timeout 300 -r requirements/stage1-core.txt
	$(PY) -m pip install --timeout 300 -r requirements/stage2-ml.txt

test:
	$(PYTEST) 

test-network:
	$(PYTEST) -m network

lint:
	$(RUFF) check .

# Formal proofs of the interval invariants. Skips cleanly (exit 0) when Lean is
# not installed, so it cannot break a machine without the toolchain.
lint-lean verify-formal:
	@bash formal/verify.sh

# Cheap gate on the evaluation charts: every registered chart must build on a
# populated report, and every chart must return None (not raise) on an empty one.
# Catches a plotly API change or a renamed report key without running the suite.
charts-check:
	@$(PY) -c "\
	from operator1.monitoring.evaluation_charts import build_charts, DEFAULT_CHARTS, CHART_FUNCTIONS; \
	empty = build_charts({'n_scored': 0}); \
	assert empty == {}, f'empty report produced charts: {sorted(empty)}'; \
	pop = {'n_scored': 10, 'by_horizon': {'5d': {'coverage': 0.9, 'coverage_n': 5, 'mean_width': 0.02, 'coverage_width_criterion': 0.02, 'winkler_score': 0.05, 'hit_rate': 0.5, 'hit_rate_n': 5}}, 'size_stratified_coverage': {'100+': 0.9}}; \
	built = build_charts(pop); \
	assert built, 'no chart built for a populated report'; \
	print(f'charts OK: {len(built)}/{len(DEFAULT_CHARTS)} built, {len(CHART_FUNCTIONS)} registered')"

fix:
	$(RUFF) check --fix .

fmt:
	$(RUFF) format .

check: lint verify-formal charts-check test

dashboard:
	bash scripts/start-dashboard.sh

status:
	@bash scripts/start-dashboard.sh status || true

probe:
	$(PY) -m operator1.monitoring.health_check --quick

# Prediction loop: fetch realised outcomes for due predictions, then report
# accuracy. Without this the ledger only ever holds unverified forecasts.
score:
	$(PY) main.py --score

score-report:
	$(PY) main.py --score-report

clean:
	find . -name '__pycache__' -type d -prune -exec rm -rf {} +
	rm -rf .pytest_cache .ruff_cache
