# Contributing to Operator 1

## Setup

```bash
python3.12 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install --timeout 300 -r requirements/stage1-core.txt
pip install --timeout 300 -r requirements/stage2-ml.txt
pip install --timeout 300 -r requirements/stage4-wrappers.txt
cp .env.example .env               # add at least one LLM key
```

Stage 3 (`torch`, ~2 GB) is only needed for the LSTM/transformer models. Every
other path degrades gracefully without it.

## Before opening a pull request

```bash
make lint        # ruff check .
make test        # pytest (live network tests skipped)
```

Both must pass. `make check` runs them in sequence.

## Code conventions

- **Python 3.12**, pinned in `.python-version`.
- **Line length 100**, configured in `pyproject.toml`. It is set from the measured
  p99 of the existing code (96), so it fits the codebase rather than forcing a
  mass reformat.
- **Type hints** on public functions. The codebase uses `from __future__ import
  annotations`, so builtin generics (`list[str]`, `dict[str, Any]`) are fine.
- **Docstrings** on modules and public functions. Explain *why* a non-obvious
  choice was made, not what the next line does.

### Exceptions and graceful degradation

Market wrappers are expected to fail: exchange endpoints go down, rate-limit, and
deploy Web Application Firewalls. Broad exception handling in `operator1/clients/`
is **intentional** so one dead exchange cannot abort a whole run.

Two rules follow from that:

1. Catch narrowly when the failure is local and recoverable.
2. When catching broadly, always log with enough context to diagnose:
   `logger.warning("X failed: %s", exc)` — never a bare `except: pass` in new code.

`BLE001` is therefore enforced per-module rather than globally (see
`pyproject.toml`); there is no blanket exemption.

### Adding a market wrapper

1. Implement the wrapper in `operator1/clients/<region>_<exchange>.py`.
2. Register it in `operator1/clients/pit_registry.py`.
3. Add a probe so health checks cover it (see `operator1/monitoring/wrapper_probes.py`).
4. If it needs a new package, pin it in **both** `requirements/stage4-wrappers.txt`
   and `requirements.txt` — the latter is the union and is what `pip install -r
   requirements.txt` uses.

### Adding a config key

Config is loaded through `operator1/config_loader.py`. Add the value to the
relevant YAML in `config/`, and give it a default in code so a missing key does
not break existing installs.

## Tests

- Unit tests need no network and no API keys.
- Tests that hit live endpoints **must** carry `@pytest.mark.network`. They are
  skipped by default and run with `pytest -m network`.
- Golden fixtures live in `tests/fixtures/`. Regenerate with
  `python tests/generate_golden_data.py` and update `tests/fixtures/expected_ranges.yml`
  when a change is *intentionally* altering output ranges.

## Commit messages

Explain the change and its effect. If it fixes a documented defect, reference the
relevant `plans/fix-*.md`.
