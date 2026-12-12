# Running this repo on GitHub — requirements, learned from GitHub's own docs and real projects

*Researched 2026-12-11. Sources: `github/docs` (limits, workflow syntax, billing),
`actions/setup-python` README, and `pandas-dev/pandas` `.github/workflows/unit-tests.yml`
as a real-world reference for a heavy public Python suite.*

---

## PART 1 — Why GitHub Actions, in one verified sentence

From `github/docs/data/reusables/actions/actions-billing.md`:

> "GitHub Actions usage is **free for standard GitHub-hosted runners in public
> repositories**, and for self-hosted runners."

This repo is **public** (verified: `gh repo view --json visibility` → `PUBLIC`), and
its suite is **CPU-only** (2,395 tests; no `cuda`/`.cuda()` references anywhere in
`tests/`). So the compute we need is free, and we are not the kind of user Colab's
ToS is written to discourage.

---

## PART 2 — The hard limits (from `actions/reference/limits.md`)

| Limit | Value | Bites us? |
|---|---|---|
| **Job execution time** (GitHub-hosted) | **6 hours** per job | No — our suite is minutes |
| Workflow run time (incl. waiting) | 35 days | No |
| **Job matrix** | 256 jobs per run | No |
| Re-runs | 50 per run | Not likely |
| **Workflow file size** | **500 KB** | No |
| **Concurrent jobs, Free plan** | **20** (5 max macOS) | No |
| Trigger events | 1,500 / 10 s / repo | No |
| Queued runs | 500 / 10 s | No |
| Cache uploads | 200/min | No |
| Self-hosted job queue | 24 h before auto-cancel | N/A |
| Self-hosted job execution | 5 days | N/A |
| Check runs per suite | 50,000 | No |
| **Action versioning** | must pin a ref; SHA is safest | **Yes — see Part 4** |

**Free-plan concurrency is 20 jobs.** That is the one figure to remember: a matrix
of 2–4 jobs is well within it.

---

## PART 3 — What a workflow *is* (from `workflows-and-actions/workflow-syntax.md`)

- File must live in **`.github/workflows/`** and have a `.yml` or `.yaml` extension.
- Top-level keys: `name`, `run-name`, `on`, `permissions`, `env`, `defaults`,
  `concurrency`, `jobs`.
- `jobs.<id>` keys: `runs-on`, `steps`, `needs`, `if`, `env`, `timeout-minutes`,
  `strategy.matrix`, `permissions`, `concurrency`, `outputs`, `services`, `container`.
- **`steps[*]` must have either `uses:` or `run:`.** A step with neither — or with a
  malformed `run:` — produces no command. *This is exactly the bug in our current
  workflow.*
- **Steps run in separate processes**, so `export` does not survive a step boundary.
  Use `env:` or `$GITHUB_ENV`.
- `defaults.run.shell` is worth setting: pandas uses
  `bash -euox pipefail {0}` so a failing command in a pipe still fails the step.

---

## PART 4 — Requirements specific to *this* repo

### 4.1 Python version

`mise.toml` pins `python = "3.12.3"`. `actions/setup-python` resolves from the
**hosted tool cache** first and only downloads on a miss, so `'3.12'` (not the full
patch) is both faster and stable. The action's own README recommends always setting
it explicitly rather than relying on the runner default.

### 4.2 Dependencies are already split into 4 stages

```
requirements/stage1-core.txt      (30s; contains pytest==9.0.2)
requirements/stage2-ml.txt
requirements/stage3-deeplearning.txt
requirements/stage4-wrappers.txt
```

Only **2 test files** import the heavy stack (`test_phase6_forecasting.py`,
`test_vae_imputer.py`). So the useful shape is:

- **core job**: `stage1-core.txt` only → runs the ~2,390 non-ML tests fast;
- **ml job**: `+ stage2-ml.txt` → runs the ML subset.

### 4.3 Caching

`actions/setup-python` has built-in pip caching (`cache: 'pip'`), keyed on a
dependency-file hash. Docs note it only helps if versions are pinned — ours **are**
(`numpy==2.4.2`, `pandas==2.3.3`, …), so caching will actually hit.

### 4.4 Permissions

Follow the official recommendation:
```yaml
permissions:
  contents: read
```
(pandas goes further: top-level `permissions: {}` then `contents: read` per job —
deny-by-default. Worth copying.)

---

## PART 5 — The patterns to copy from pandas (a real heavy public Python suite)

| Pattern | pandas does | Why it matters for us |
|---|---|---|
| **Triggers** | `push` + `pull_request` on specific branches, with `paths-ignore` for `doc/**` | Avoids spending CI on docs; we should ignore `plans/**`, `cache/**` |
| **`timeout-minutes`** | 90 per job | A hung job dies instead of burning 6 h |
| **`fail-fast: false`** | yes | One matrix leg failing does not cancel the others — you see the whole picture |
| **`concurrency` + `cancel-in-progress: true`** | per matrix leg | Superseded pushes do not pile up |
| **Deny-by-default permissions** | `permissions: {}` at top, `contents: read` per job | Least privilege |
| **Pinned action SHAs** | `actions/checkout@3d3c42e5… # v7.0.1` | Docs: *"Using the commit SHA of a released action version is the safest"* |
| **`shell: bash -euox pipefail`** | in `defaults.run` | A failure mid-pipe still fails |
| **Separate `Test` and `single_cpu` steps** | marker-based split | Equivalent to our ML/non-ML split |
| **`if: always()`** for log upload | yes | Diagnostics survive a failed test step |
| **`fetch-depth: 0`** + `persist-credentials: false` | yes | Only if you need history; the credentials flag is safer |

---

## PART 6 — What is *wrong* with our current workflow (measured)

`gh run list` shows every run failing in **13–16 s**. Reading
`gh run view --log-failed`:

**Bug 1 — setup dies before tests:**
```
mise install: ✗ python@3.12.3 · failed: No GitHub artifact attestations found
ERROR Failed to install core:python@3.12.3
To disable attestation verification, set MISE_PYTHON_GITHUB_ATTESTATIONS=false
```
`jdx/mise-action@v2` cannot install 3.12.3 because the release has no build
attestations. Nothing after it runs.

**Bug 2 — the test step has no command:**
```yaml
- name: Run integration tests (synthetic data only)
    pytest tests/test_integration_*.py ...     # 4-space indent, no `run:` key
```
YAML parsed that as keys *of the step*, so the step has neither `uses` nor `run`.
Even with setup fixed, **zero tests would execute**.

**Bug 3 — needless indirection.** `pytest==9.0.2` is already in
`requirements/stage1-core.txt`, so mise exists only to provide a Python that
`setup-python` provides natively and faster.

---

## PART 7 — The checklist (what we need, item by item)

| # | Requirement | How we satisfy it |
|---|---|---|
| 1 | Workflow file in `.github/workflows/*.yml` | ✅ exists (needs rewrite) |
| 2 | Valid `on:` trigger | `push` + `pull_request` (we have `pull_request` only) |
| 3 | Python interpreter | `actions/setup-python@v5` with `python-version: '3.12'` |
| 4 | Dependency install | `pip install -r requirements/stage1-core.txt` |
| 5 | A `run:` for every step | **missing today** — the core bug |
| 6 | Permissions | `contents: read` |
| 7 | Timeout | `timeout-minutes: 30` per job |
| 8 | Concurrency | `cancel-in-progress: true` |
| 9 | Caching | `cache: 'pip'` |
| 10 | Matrix split | core vs ml (only 2 files need ML) |
| 11 | `fail-fast: false` | so both legs report |
| 12 | Pinned actions | SHA or a major tag |
| 13 | Artifacts | upload the JUnit XML so a failure is inspectable |
| 14 | Paths filter | ignore `plans/**`, `cache/**`, `*.md` |
| 15 | Repo public (for free minutes) | ✅ already public |

---

## PART 8 — The recommended workflow (ready to install)

```yaml
name: Tests

on:
  push:
    branches: [main, feature/hygiene-typecheck-loop-closure]
  pull_request:
  workflow_dispatch:        # manual trigger for a one-off full run

permissions:
  contents: read

concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true

defaults:
  run:
    shell: bash -euox pipefail {0}

jobs:
  tests:
    runs-on: ubuntu-latest
    timeout-minutes: 45
    strategy:
      fail-fast: false
      matrix:
        include:
          - name: core
            requirements: requirements/stage1-core.txt
            ignore: "--ignore=tests/test_phase6_forecasting.py --ignore=tests/test_vae_imputer.py"
          - name: ml
            requirements: requirements/stage2-ml.txt
            ignore: ""
    name: pytest (${{ matrix.name }})
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
          cache: pip
      - name: Install dependencies
        run: pip install -r ${{ matrix.requirements }}
      - name: Run tests
        run: |
          python -m pytest tests/ -q \
            ${{ matrix.ignore }} \
            --junitxml=junit-${{ matrix.name }}.xml
      - name: Upload results
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: junit-${{ matrix.name }}
          path: junit-${{ matrix.name }}.xml
          if-no-files-found: ignore
```

Notes on this draft, so nothing is assumed:
- `--ignore` on the core leg keeps the 2 ML files out of a job that has no ML
  deps; the ml leg runs everything (simplest correct split for a first run).
- `workflow_dispatch` gives us the manual "run the whole thing now" button we have
  been missing — the Kaggle equivalent of `monitor`.
- The `2,395 tests` figure comes from `pytest --collect-only`.

---

## PART 9 — What is still unverified

- **Whether the 2,395 tests actually pass on a clean Linux box.** They passed
  locally, but locally `.venv` has more installed than `stage1-core` alone. The
  first CI run is the measurement — and is exactly the answer we have been unable
  to get from Kaggle's queue.
- **Install time for `stage2-ml.txt`.** Not measured. If it is heavy, split it into
  its own matrix leg (it already is) so the core job still reports fast.
- **Whether any test reaches the network.** `pyproject.toml` marks live tests and
  ignores them via `addopts`, but a `network`-marked test that is not also
  `live`-marked would try to call out. CI has internet, so this may pass silently
  rather than fail honestly. Worth checking after the first run.
- **DeepWiki** (the logic-tree site) was unreachable: HTTP 429 behind a Vercel
  security checkpoint. Not used as a source.
---

## PART 10 — RESULT: the full suite runs on GitHub and passes

First green run, measured from the JUnit artifact of run `48899051123`:

```
tests=2302  failures=0  errors=0  skipped=75  time=973.984s (16.2 min)
```

11 separate attempts to get this number from Kaggle's queue produced nothing
(the kernel never left QUEUED). GitHub produced it on the second corrected run.

### The three fixes that got it there, in order

| Attempt | Symptom | Cause |
|---|---|---|
| `integration-tests.yml` (2 months of runs) | failed in 13-16 s, always | `mise-action` could not install python@3.12.3 (no attestations), **and** the test step had no `run:` key |
| tests.yml v2 | `ModuleNotFoundError: plotly` at collection | `evaluation_charts.py` imports plotly at module scope; it was declared only in stage4 |
| tests.yml v3 | 20 failures, all `ModuleNotFoundError` (sklearn, statsforecast, yfinance, curl_cffi) | I installed `stage1-core` only; the suite spans all four stages |

The last two were both *my* errors in the workflow, and both were caught by
reading the failure rather than re-running and hoping.

### Verified, not assumed

- `test_split_estimator.py` and `test_model_probe.py` — the files CI reported as
  failing — pass locally: **117 passed, 2 skipped**. So those failures were the
  install set, not defects.
- The dashboard had **6 lines** of comment mentioning a forbidden identifier
  (`proc.stdout`) and that alone failed an architectural guard test. Rewording the
  comment fixed it; the guard itself was correct and was not weakened.
- `requirements.txt` is documented in its own header as *"the UNION of every
  requirements/stage*.txt file"*, which is exactly what a test run needs.

### Cost

The repository is public, and GitHub's docs state Actions usage is free for
standard hosted runners in public repositories. This run cost nothing.
