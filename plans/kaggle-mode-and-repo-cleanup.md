# Operator 1 on Kaggle — research findings + run plan (v5, final)

Goal: Kaggle is a **remote compute backend for the existing local dashboard**.
No second dashboard. Results land on the laptop and render in the existing
Report tab.

---

# PART 0 — RESEARCH: how Kaggle actually works

All facts below are from primary sources: the installed `kaggle` SDK source,
`Kaggle/docker-python` (the image Kaggle builds notebooks from), and the
platform's documented limits. Kaggle's HTML docs are JS-only shells and return
no text, so they are not used as evidence.

## 0.1 The execution model

A Kaggle "notebook"/"kernel" is a **script or notebook that Kaggle runs on its
own machine**, in a container built from `Kaggle/docker-python`.

| Fact | Value | Source |
|---|---|---|
| Base image | Colab runtime (`colab-images/public/cpu-runtime`) | `Dockerfile.tmpl:2-6` |
| **Python version** | **3.13** (`PACKAGE_PATH=/usr/local/lib/python3.13/dist-packages`) | `Dockerfile.tmpl:56` |
| `/kaggle/input` | **read-only** mounts of attached datasets | Kaggle forums (NFS mount) |
| `/kaggle/working` | writable, **not** persisted between sessions; survives only as the run's "output" | platform behaviour |
| Runtime cap | ~12 h CPU/GPU, 9 h TPU | platform docs |
| Internet | per-notebook flag (`enable_internet`) | metadata field |
| Output retrieval | `api.kernels_output(kernel, path, file_pattern)` | SDK source |

Implications for this repo:
1. Code must arrive **via `/kaggle/input`** (a dataset) — nothing else survives.
2. Anything the run must return must be written under `/kaggle/working`.
3. `pip install` output goes to `/kaggle/working`-adjacent site-packages that
   **do not persist** to the next session → installs are per-run.

## 0.2 How code is delivered: datasets

`dataset_create_new(folder, dir_mode=...)` — verified from the SDK docstring:

```
dir_mode (str): What to do with directories: "skip" - ignore; "zip" - compress and upload.
```

A dataset is a **flat bag of files**. Directories are skipped unless
`dir_mode="zip"`. This is why the current design ships **`operator1-src.zip` as
a single file with `dir_mode="skip"`** — that is the correct approach, because a
zip is one file, so nothing is skipped.

The kernel then finds it under `/kaggle/input` and extracts it. **The
architecture is sound; the zip is simply empty** (Part 1).

## 0.3 What is already installed (the big one)

From `kaggle_requirements.txt` + `Dockerfile.tmpl`, Kaggle builds on the **Colab
runtime image** and then adds its own layer.

**Strongest evidence available: `Kaggle/docker-python/tests/` proves presence.**
Kaggle keeps one CI test per package it guarantees in the image (114 test files).
Cross-referencing those against the repo's 73 third-party imports gives a
*verified* subset — not a guess:

```
repo imports PROVEN present by Kaggle's own image test suite (9 of 73):
   lightgbm, matplotlib, numpy, optuna, pandas, plotly, shap, sklearn, xgboost
```

Note what this proves and what it does not: a `test_<pkg>.py` file means Kaggle
builds and tests that package into the image. Absence of a test file does **not**
prove absence of the package (many Colab-base packages have no Kaggle test).

| Layer | Source |
|---|---|
| Colab base (`colab-images/public/cpu-runtime`) | `numpy`, `pandas`, `scipy`, `matplotlib`, `scikit-learn`, `torch`, `jax`, `tensorflow`, `keras`, `requests`, `boto3`, `bs4`, `lxml` |
| Kaggle layer (`kaggle_requirements.txt`, verified) | `optuna`, `pypdf`, `plotly-express`, `featuretools`, `gensim`, `s3fs`, `ray`, **`kaggle>=1.8.3`**, `kagglehub`, `pandas-profiling` |
| Kaggle CI-tested (verified present) | `numpy`, `pandas`, `sklearn`, `matplotlib`, `plotly`, `xgboost`, `lightgbm`, `shap`, `optuna` |
| OS | `tesseract-ocr`, `poppler-utils`, `build-essential`, `cmake`, `unzip`, `graphviz` |

**Therefore the plan installs nothing that is already proven present, and does not
assume anything unproven.** Step 3 installs the tail, then *verifies by import*
(`importlib.util.find_spec`) that only the five truly essential packages resolve:
`numpy`, `pandas`, `scipy`, `sklearn`, `torch`. Everything else is allowed to be
missing and degrades only the feature that needs it.

**So `torch` (~2 GB) does NOT need installing** — it is in the Colab base image
that Kaggle builds on. The `torch`-related pins in `requirements/stage3` must
therefore be skipped on Kaggle, not applied.

The repo imports **73 third-party modules**. Overlap with the image is large
(`numpy`, `pandas`, `scipy`, `sklearn`, `torch`, `matplotlib`, `requests`,
`yaml`→`pyyaml`, `joblib`, `PIL`, `lxml`, `bs4`, `optuna`, `kaggle`; `plotly`,
`networkx`, `statsmodels`, `xgboost` are expected from the Colab base but are
still listed defensively in `requirements-kaggle.txt` because I could not verify
them directly). The genuinely-missing set is the long tail:
`camelot`, `changefinder`, `copulae`, `curl_cffi`, `dart_fss`, `doctr`,
`dtaidistance`, `edgar`, `fpdf`, `fredapi`, `gnews`, `hmmlearn`, `ixbrl_parse`,
`jquantsapi`, `lifelines`, `miceforest`, `mplfinance`, `nselib`, `onnxruntime`,
`pdfplumber`, `pykrx`, `pypdfium2`, `pywt`, `quantstats`, `rapidfuzz`,
`ripser`, `ruptures`, `SALib`, `sdmx`, `sec_edgar_api`, `shap`, `skfuzzy`,
`statsforecast`, `statsmodels`, `stumpy`, `ta`, `tempdisagg`, `tigramite`,
`tslearn`, `twstock`, `vaderSentiment`, `wbgapi`, `xbrl_filings_api`, `xgboost`,
`yfinance`, `akshare`, `arch`, `banxicoapi`, `bcb`, `PyEMD`.

## 0.4 THE CRITICAL DISCOVERY: Python version mismatch

| | Local | Kaggle |
|---|---|---|
| Python | **3.12.3** (`mise.toml`, `python3 --version`) | **3.13** (`Dockerfile.tmpl:56`) |

Consequences, verified:

1. **The repo's pins are for 3.12 and cannot be applied on Kaggle.** Forcing
   `numpy==2.4.2` / `pandas==2.3.3` onto an image whose `torch`/`sklearn` were
   built against its own numpy is the classic way to break a Kaggle notebook
   (binary ABI mismatch in `_multiarray_umath`).
2. **The correct rule is: never reinstall what the image already provides.**
   Let Kaggle's `numpy`/`pandas`/`scipy`/`sklearn`/`torch` win. Install only the
   missing tail.
3. `camelot-py==1.0.9`, `pdfplumber==0.11.9`, `edgartools==5.19.1`, `pycvm==0.4.1`,
   `dart-fss==0.4.15`, `akshare==1.18.43`, `ixbrl-parse==0.10.1`,
   `sdmx1==2.25.1`, `python-bcb==0.3.4`, `banxicoapi==1.0.2`, `nselib==2.4.3`,
   `twstock==1.4.0`, `wbgapi==1.0.14`, `fredapi==0.5.2`, `pykrx==1.0.51`,
   `yfinance==1.2.0` — all checked against PyPI: **pure-Python or sdist, all
   declare `>=3.6..3.10`, none need a `cp313` wheel.** They install on 3.13.
4. Reproducibility caveat to state honestly: a Kaggle run uses Kaggle's numpy/
   pandas versions, so numbers can differ in the last digits from a local 3.12
   run. That is a property of the platform, not a bug. If bit-identical parity
   is ever required, the only way is to pin everything and rebuild — slow and
   fragile. Recommend: accept it, and record the versions in the report.

## 0.5 Secrets

The image ships a `kaggle_secrets` module (`UserSecretsClient`), usable only when
a secret is attached **to that exact notebook version** — which an API push
cannot arrange. The repo already avoids this by shipping `kaggle.env` **inside
the private dataset** (`_write_key_files`). That decision is correct and stays.

## 0.6 What the SDK can and cannot do

| Need | API | Notes |
|---|---|---|
| Create dataset | `dataset_create_new` | `dir_mode="skip"` |
| New dataset version | `dataset_create_version` | burns a version slot |
| Push/run code | `kernels_push(folder, timeout, acc, no_run)` | **no "re-run existing version"**; `no_run=True` only saves |
| Poll status | `kernels_status` | |
| Stream logs | `kernels_logs`, `kernels_logs_stream` | |
| Pull outputs | `kernels_output(kernel, path, file_pattern)` | |
| Kernel files | `kernels_list_files` | |

There is **no** API to re-execute an existing version, so a run always implies a
push (a new version of the *same* slug) and therefore a fresh container.

---

# PART 1 — State of the repo today (verified by execution)

## 1.1 Kaggle has never received any source code

```
$ python3 -c "build_repo_zip(...); print(z.namelist())"
ZIP MEMBERS: ['requirements.txt', 'README.md']
SIZE: 2190 bytes
```

The dataset `AbduK5/operator1-src` contains **2 files and no code**.

## 1.2 Two independent causes

**(a) Absolute-path ignore match.** `build_repo_zip`/`repo_fingerprint` test
`any(part in _IGNORE_DIRS for part in p.parts)` on an **absolute** path. The
checkout is `/home/manem/Downloads/**whatisyourname-main**/...` and
`"whatisyourname-main"` is in `_IGNORE_DIRS` (`kaggle_runner.py:76`).

```
absolute parts: ('/', 'home', 'manem', 'Downloads', 'whatisyourname-main')
intersection with _IGNORE_DIRS: {'whatisyourname-main'}
shipped files: 0    skipped: 407
```

**(b) `main.py` is in neither list.** `_COPY_DIRS=("operator1","config",
"requirements")`, `_COPY_FILES=("requirements.txt","README.md")`. After fixing
(a) alone: `main.py in bundle? False`.

## 1.3 Downstream consequence

```
empty zip → kernel _find_source_dir() → None → _stage_source() returns 2
          → kernel exits BEFORE secrets check, pip install, and main.py
```

The only artifact ever pulled back is a log containing the **test fixture**
string `[1/3] Running sub-stage 1.1.1` — no `company_profile.json`, no report.

## 1.4 Other defects (never reached, so never noticed)

| # | Defect | Evidence |
|---|---|---|
| D1 | `repo_fingerprint` hashes only the **filename** of `_COPY_FILES` | `:114 digest.update(f.encode())`, no `read_bytes()` |
| D2 | `kernel_fingerprint` computed, stored, **never compared** | only at `:906` and `:980` |
| D3 | `_IGNORE_SUFFIXES` defined, **never used** | `:79` |
| D4 | Kernel installs `nicegui` + `pytest` which `main.py` never imports | `grep -rn nicegui main.py operator1/` → none |
| D5 | Kaggle outputs written to `cache/kaggle/<owner>_<kernel>/`, dashboard reads `cache/` | `:835` vs `dashboard.py:1458` |
| D6 | Kaggle health check never runs *on* Kaggle | kernel only runs `main.py` |
| D7 | Nested duplicate repo `whatisyourname-main/` (31 MB) | `du -sh` |

---

# PART 2 — The plan

Ordered by "does anything work without it". Each step is independently
revertible.

## Step 1 — Ship real code (BLOCKER, fixes 1.1/1.2/D1/D3)

**File: `operator1/monitoring/kaggle_runner.py`**

```python
# 1a. one helper, used by BOTH repo_fingerprint() and build_repo_zip()
def _is_ignored(rel: Path) -> bool:
    """Match on the repo-RELATIVE path.

    Absolute paths contain the checkout directory name; when that name happens
    to be in _IGNORE_DIRS the whole tree is excluded. Relative paths never
    contain the root, so a nested folder named the same is still skipped.
    """
    if any(part in _IGNORE_DIRS for part in rel.parts):
        return True
    return rel.suffix in _IGNORE_SUFFIXES
```

```python
# 1b. repo_fingerprint(): use rel, and hash file CONTENT (fixes D1)
for d in _COPY_DIRS:
    for p in sorted((REPO_ROOT / d).rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(REPO_ROOT)
        if _is_ignored(rel):
            continue
        digest.update(str(rel).encode())
        digest.update(p.read_bytes())
for f in _COPY_FILES:
    p = REPO_ROOT / f
    if p.is_file():
        digest.update(f.encode())
        digest.update(p.read_bytes())  # <-- was missing
```

```python
# 1c. build_repo_zip(): same helper + refuse to ship an empty bundle
def build_repo_zip(dest: Path) -> None:
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for d in _COPY_DIRS:
            for p in (REPO_ROOT / d).rglob("*"):
                if p.is_file():
                    rel = p.relative_to(REPO_ROOT)
                    if not _is_ignored(rel):
                        z.write(p, rel)
        for f in _COPY_FILES:
            p = REPO_ROOT / f
            if p.is_file():
                z.write(p, f)
        if not any(n == "main.py" or n.endswith("/main.py") for n in z.namelist()):
            raise RuntimeError(
                "Refusing to upload a source dataset with no main.py. "
                f"Checked _COPY_DIRS={_COPY_DIRS} _COPY_FILES={_COPY_FILES}"
            )
```

```python
# 1d. main.py must be shipped (fixes 1.2b)
_COPY_FILES = ("main.py", "requirements.txt", "requirements-kaggle.txt", "README.md")
```

**Keep** `"whatisyourname-main"` in `_IGNORE_DIRS` — with relative matching it can
only match a *nested* copy, so Step 1 no longer depends on Step 7.

**Acceptance (verified by simulation of exactly this change):**

```
members: 220   size: 17,353,088
has main.py: True
has operator1 pkg: True
has config: True
has __pycache__: False
```

## Step 2 — `requirements-kaggle.txt` (new file; fixes D4, and 0.4)

The rule from 0.4: **never reinstall what the image provides**; pin nothing that
touches the numeric stack.

```text
# Kaggle-only install set. NOT used on the laptop.
# Kaggle's image is Python 3.13 (Kaggle/docker-python) and already provides, at
# minimum (verified): numpy, pandas, sklearn, matplotlib, plotly, optuna,
# xgboost, lightgbm, shap, plus the Colab base (torch, scipy, requests, lxml).
# DO NOT reinstall those: doing so can break the image's torch/sklearn ABI.
# Only the genuinely-missing tail is listed here. No pins: the image owns the
# numeric stack, and pinning it is how Kaggle notebooks break.

# --- modeling / stats ---
# xgboost, lightgbm, shap are proven present; they are omitted deliberately.
# statsmodels/networkx are *expected* from the Colab base but unverified, so they
# are listed: pip is idempotent and will no-op if already satisfied.
statsmodels
ruptures
hmmlearn
arch
mapie
dtaidistance
PyWavelets
ta
lifelines
changefinder
copulae
stumpy
miceforest
SALib
scikit-fuzzy
tigramite
statsforecast
vaderSentiment
EMD-signal
tempdisagg
tslearn
ripser

# --- data-source wrappers (pure-python / sdist, all install on 3.13) ---
yfinance
wbgapi
fredapi
sdmx1
python-bcb
banxicoapi
pykrx
baostock
twstock
nselib
akshare
edgartools
sec-edgar-api
dart-fss
jquants-api-client
ixbrl-parse
xbrl-filings-api
pycvm
gnews
feedparser
curl_cffi

# --- filing / PDF extraction ---
pdfplumber
pdf2image
camelot-py

# --- outputs (report stage) ---
fpdf2
quantstats
mplfinance

# --- explicitly NOT installed: nicegui (dashboard-only), pytest (tests only),
#     python-doctr (~800 MB OCR, optional), onnxruntime (optional CAPTCHA solver)
```

Notes:
- **No version pins.** The image owns the numeric stack; pinning here is how
  Kaggle notebooks break.
- `python-doctr` and `onnxruntime` are excluded because every import of them is
  **function-local and optional** — verified:
  `fuzzy_pdf_parser.py:387,1379` (`import camelot`, `from doctr...`),
  `missing_data_estimator.py:95`, `pattern_detector.py:189`,
  `six_derived_proxies.py:2999` are all inside functions. A missing optional
  degrades one feature, not the run. They can be migrated in later if the run
  proves stable.
- `kaggle` is **already in the image** (`kaggle>=1.8.3`), so the earlier
  `pip install kaggle` line is unnecessary on Kaggle (keep it only in the local
  `stage4` file).

## Step 3 — Kernel install block (fixes 0.1.3 / D4)

**File: `kaggle_runner.py`, inside the `script = '''...'''` template.**

```python
print("Installing Operator 1 extras (image already has numpy/pandas/torch)...", flush=True)
REQ = "requirements-kaggle.txt"
if pathlib.Path(REQ).exists():
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "-q",
            "--timeout",
            "300",
            "--retries",
            "3",
            "--no-input",
            "-r",
            REQ,
        ],
        check=False,
    )
else:
    # Fallback to the laptop's staged files if the Kaggle subset is missing.
    for stage in (
        "requirements/stage1-core.txt",
        "requirements/stage2-ml.txt",
        "requirements/stage3-deeplearning.txt",
        "requirements/stage4-wrappers.txt",
    ):
        if pathlib.Path(stage).exists():
            subprocess.run(
                [sys.executable, "-m", "pip", "install", "-q", "--timeout", "300", "-r", stage],
                check=False,
            )
```

Also **verify the install** instead of assuming it worked — a missing optional is
fine, a missing *core* is not:

```python
CORE = ["numpy", "pandas", "scipy", "sklearn", "torch"]
missing = [m for m in CORE if importlib.util.find_spec(m) is None]
if missing:
    print("FATAL: core packages missing after install: " + ", ".join(missing), flush=True)
    return 4
```

This turns a silent 40-minute failure into an exit code the poller can report.

## Step 4 — Results back to the dashboard (fixes D5)

**File: `kaggle_runner.py`**

```python
_PUBLISH_ALLOW = (
    "company_profile.json",
    "estimation_coverage.json",
    "data_quality_report.json",
    "report",
)


def _publish_artifacts(artifacts_dir: Path, target: Path = Path("cache")) -> list[str]:
    """Copy a finished kernel's outputs into the dashboard's cache/.

    Allowlisted only: a run must never overwrite dashboard-owned state
    (dashboard_state.json, run_state/, analysis_history.json).
    """
    published: list[str] = []
    for name in _PUBLISH_ALLOW:
        src = artifacts_dir / name
        if not src.exists():
            continue
        dst = target / name
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        published.append(name)
    if published:
        (KAGGLE_DIR / "last_published.json").write_text(
            json.dumps(
                {
                    "at": datetime.now().astimezone().isoformat(),
                    "from": str(artifacts_dir),
                    "files": published,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    return published
```

Call it in `_poll_kernel` right after the artifact pull (`:844`) and include the
result in `run_done`.

**Why the kernel writes `--output-dir /kaggle/working/cache` and not a nested
`:company` dir** — verified from `main.py`:
`profile_path = Path(args.output_dir)/"company_profile.json"` (`:3629`),
`output_dir=Path(args.output_dir)/"report"` (`:3687`), quality report at
`Path(args.output_dir)/"data_quality_report.json"` (`:2984`). All flat under the
output dir, so the allowlist above is exactly right.

## Step 5 — Report tab fallback (belt-and-braces for D5)

**File: `dashboard.py`**

```python
def _report_sources() -> list[Path]:
    """Local cache first, then the newest Kaggle artifact dir that has a profile."""
    sources = [Path("cache")]
    kdir = Path("cache/kaggle")
    if kdir.is_dir():
        cands = [c for c in kdir.iterdir() if c.is_dir() and (c / "company_profile.json").exists()]
        cands.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        sources.extend(cands)
    return sources
```

`render_report()` (`:1455-1479`) iterates `_report_sources()` instead of
hardcoding `cache/report` + `cache/company_profile.json`. `cache/` stays first,
so local runs behave exactly as today.

## Step 6 — Kaggle-side health check (fixes D6)

**`kaggle_runner.py`:** add `--health-only`; a `health` key in `job.json` makes the
kernel command

```python
[sys.executable, "-m", "operator1.monitoring.health_check", "--json", "--kaggle"]
```
with stdout tee'd to `cache/wrapper_health.json`, which Step 4 then publishes.

**`dashboard.py`:** the Health tab's "Run Kaggle Check" spawns this when
`state.kaggle_mode` is on.

Caveat: a health run emits no `[n/m] Running sub-stage` lines, so the progress
bar stays at 0 %. Emit one `kaggle_status` label instead of faking progress.

## Step 7 — Kernel fingerprint compare (D2; upload saving only)

Persist the kernel bundle to `cache/kaggle/kernel_bundle/` (today it lives in a
`tempfile.mkdtemp()` deleted at `:1000`) and skip the *rebuild* when
`previous["kernel_fingerprint"] == kfp`.

**Be honest about what this buys:** Kaggle has no re-run API (§0.6), so the
kernel still runs and `pip install` still runs. This saves only the packaging
step. Because §0.3 established the image already ships the heavy packages,
install time is no longer the main cost, so this is a low-priority optimisation.

## Step 8 — Settings rows for Kaggle credentials (D-minor)

`load_env_keys` (`dashboard.py:230-232`) → add `"KAGGLE_USERNAME","KAGGLE_KEY"`;
add two rows to the settings table (`:2716-2737`). `_write_key_files` already
ships them via `load_secrets()`.

## Step 9 — Repo cleanup (D7)

Delete the nested `whatisyourname-main/` (31 MB) after:

```bash
grep -rn "whatisyourname-main" --include=*.py --include=*.sh --include=*.toml . \
  | grep -v "^./whatisyourname-main/"
diff -rq --exclude=cache --exclude=.venv --exclude=__pycache__ \
  whatisyourname-main/ . | head
```

Do **not** delete `.venv` (258 MB, needed locally) or `cache/` (live state).

---

# PART 3 — Ripple analysis

| Change | Touches | Risk | Mitigation |
|---|---|---|---|
| Step 1 relative ignore | `repo_fingerprint`, `build_repo_zip` | fingerprint changes once → one extra dataset upload | Desired: it's the first *correct* fingerprint. |
| Step 1 `main.py` in `_COPY_FILES` | fingerprint, zip | none | `main.py` has no root-level siblings needing shipping (verified by AST scan of all root modules). |
| Step 1 raise-on-empty | push path | aborts a bad push early | That is the intent. |
| Step 2 unpinned Kaggle reqs | run output values | last-digit numeric drift vs local 3.12 | Document Kaggle's numpy/pandas versions in the report; accept as platform property. |
| Step 2 dropping `doctr`/`onnxruntime` | UK Companies House OCR, Bundesanzeiger CAPTCHA | those specific features degrade | All imports are function-local (verified), so nothing else breaks. Add back if the run proves stable. |
| Step 3 core-import gate | kernel exit code | new failure mode `4` | Poller already surfaces non-zero exit + log. |
| Step 4 publish | `cache/company_profile.json` | could clobber a local run's profile | Allowlist + only on `COMPLETE` + `last_published.json` audit trail. |
| Step 5 report fallback | `render_report` | none | `cache/` remains first. |
| Step 6 health kernel | single-run lock in `rc.start_run` | a health run blocks a pipeline run | Intended (one remote box); surfaced in the notify text. |
| Step 7 bundle persistence | disk under `cache/kaggle/` | growth | `cache` is already excluded from the dataset zip. |
| Step 9 delete nested repo | anything referencing it | none found besides `_IGNORE_DIRS` | grep+diff gate; the entry stays in `_IGNORE_DIRS` and is harmless under relative matching. |

## Verified NOT broken (so the plan does not touch them)

- `_find_source_dir()` / `_stage_source()` logic is correct — it fails only
  because the zip is empty.
- `_wait_dataset_ready()` and `_dataset_has_key_file()` are sound: they gate the
  kernel push on the new dataset version actually being live, which prevents the
  empty-`/kaggle/input` race.
- `_poll_kernel()`: SSE streaming with a polling fallback, bounded consecutive
  failures, terminal-state handling, artifact pull — all sound.
- The `telemetry` bridge (kernel log lines → `run_state` events → local
  `render_run_monitor`) is sound and is what makes "connected to my dashboard"
  true without a second dashboard.
- The `kaggle.env`-in-dataset approach is the correct answer to Kaggle's
  secret-attachment limitation.

---

# PART 4 — Iteration log (why v5)

**v1** "skip `pip install` when the fingerprint matches" — rejected: a fresh
container has no installed packages, so skipping install breaks the run.

**v2** "ship a prebuilt virtualenv as a dataset" — rejected: `/kaggle/input` is
read-only and venvs are not relocatable (baked absolute `.so` paths).

**v3** "copy artifacts back + trim requirements" — correct but irrelevant: I had
not verified that any code reached Kaggle.

**v4** "fix the absolute-path ignore bug" — necessary, insufficient: `main.py`
was still not in `_COPY_FILES`.

**v5 (this)** — established by simulation that code ships (220 members), then
researched the image and found the **Python 3.12 vs 3.13 mismatch**, which
invalidates v3/v4's "install the pinned requirements" premise. The plan now
installs only the missing tail and never touches the image's numeric stack.

**v5 revision** — after checking `dir_mode` in the SDK I confirmed the
single-zip-in-a-dataset design is correct (directories would be skipped, a zip
file is not), so Step 1 keeps the existing architecture instead of replacing it.

---

# PART 5 — Execution order

| # | Step | Gate |
|---|---|---|
| 1 | Ship real code (+ 3 tests) | simulation: 220 members, `main.py` present, no `__pycache__` |
| 2 | `requirements-kaggle.txt` | file parses; `nicegui`/`pytest` absent |
| 3 | Kernel install block + core gate | `compile(_kernel_script(...))` |
| 4 | `_publish_artifacts` | unit test: copies allowlist only |
| 5 | Report fallback | `test_dashboard_decoupling` passes |
| 6 | Health-only mode | `--health-only` reaches health_check CLI |
| 7 | Fingerprint compare | optional; skip if time-boxed |
| 8 | Settings rows | manual |
| 9 | Delete nested repo | grep+diff clean |

**First live proof after Step 3** (the moment the pipeline can actually run):
toggle Kaggle Mode, run `ca_sedar / AAPL`, and confirm in the kernel log:
`Source staged` → `core imports OK` → `main.py` output → `company_profile.json`
appears in the local `cache/`.

---

# PART 6 — Test plan

| Test | Expected |
|---|---|
| `test_build_repo_zip_ships_source` | zip has `main.py` + `operator1/...`, no `__pycache__` |
| `test_build_repo_zip_refuses_empty` | raises when nothing resolves |
| `test_repo_fingerprint_changes_with_content` | editing `requirements.txt` changes the hash |
| `test_publish_artifacts_allowlist` | copies `company_profile.json` + `report/`, never `dashboard_state.json` |
| `test_kaggle_requirements_excludes_gui` | no `nicegui`, no `pytest`, has `torch`-free core note |
| existing `tests/test_kaggle_runner.py` | 13 passed |
| `tests/test_health_check.py` | 20 passed |
| `tests/test_dashboard_decoupling.py` | passes |
| template compiles | `compile(_kernel_script([...]), "<k>", "exec")` |

---

# PART 7 — Out of scope / explicit limits

- **No GUI on Kaggle.** The kernel stays headless (it never imports `nicegui`;
  `dashboard.py` is not shipped). All UI stays on the laptop.
- **No "re-run existing version"** — the Kaggle API has no such call.
- **`/kaggle/working` does not persist** between sessions; installs are per-run.
  This is a platform property, not a defect we can fix.
- **Numeric parity with local 3.12 is not guaranteed**; the platform is 3.13.
- `python-doctr` / `onnxruntime` are intentionally not installed on Kaggle in
  this plan, so UK-OCR / Bundesanzeiger-CAPTCHA features degrade there.
- Deleting `.venv` or `cache/`.
---

# PART 8 — v6: executed, plus external comparison

Status of the plan above, verified by running it rather than reading it.

## 8.1 What is now DONE

| Step | State | Proof |
|---|---|---|
| 1 Ship real code | **done** | bundle 2 files -> **225 members, 17.4 MB**, `main.py` + `operator1/` present, no `.pyc`/`__pycache__`/`cache/` |
| 2 `requirements-kaggle.txt` | **done** | file exists, unpinned, no `nicegui`/`pytest`/`torch` |
| 3 Kernel install block + core gate | **done** | template compiles; installs `requirements-kaggle.txt`; returns exit **4** if numpy/pandas/scipy/sklearn missing; stage3 deliberately not applied |

Both causes in Part 1 were correct. `_is_ignored()` matches the **relative** path
now; `_COPY_FILES` carries `main.py` and `requirements-kaggle.txt`;
`build_repo_zip()` raises when the bundle has no `main.py`.

Also fixed (pre-existing, found here): `kernel_slug` was the hardcoded literal
`operator1-ca-sedar-aapl` for **every** job while the job's own `company` was
read and ignored, so any other target pushed under AAPL's name and two distinct
jobs collided on one kernel. Now derived per `(market, company)` and
byte-identical for `ca_sedar/AAPL`.

## 8.2 What is NOT done (the honest gap list)

| Step | State | Why it matters |
|---|---|---|
| 4 `_publish_artifacts` | **not done** | artifacts land in `cache/kaggle/<owner>_<kernel>/`; nothing copies `company_profile.json`/`report/` into `cache/`, so the Report tab still won't show a Kaggle run |
| 5 Report-tab fallback | **not done** | same symptom as 4 |
| 6 Kaggle-side health check | **not done** | `health_check --kaggle` exists but no `--health-only` path in the runner |
| 7 fingerprint compare | **not done** | low value: saves packaging only, since Kaggle has no re-run API |
| 8 Settings rows | **not done** | credentials already ship via the dataset, so this is convenience |

Remaining kernel-side risks worth checking on the first live run:
`enable_gpu`/`enable_tpu` are hardcoded `False` and no `acc` is passed to
`kernels_push`, so a GPU is never requested. That is correct while the models
fall back to CPU, but it is *why* `fit_lstm`/`fit_transformer` fall back. Ask for
GPU explicitly (`acc="NvidiaTeslaT4"`) only when the run needs it.

## 8.3 External comparison (researched, not assumed)

| Project | Pattern | What we adopted / lack |
|---|---|---|
| **Kaggle Studio** (VS Code, 8.1k installs) | "Develop locally, run on Kaggle compute": push script, toggle gpu/tpu, **auto-download outputs to `.kaggle-outputs/`** | Same architecture as ours. Their artifact auto-download is exactly our missing Steps 4-5. |
| **kaggle-notebook-deploy** / `kaggle-script-action` | `git push` -> GitHub Actions -> `kernels push` | Fire-and-forget; no local stream. We are closer to the target than these. |
| **kernelpipes** | DAG of kernel steps + separate status-poll steps | Pipeline composition on Kaggle. Out of scope for one company, relevant if we ever fan out markets. |
| **Kaggle CLI reference** | `push --timeout --accelerator --no-run`, `logs --follow --interval` | Confirms `acc`/timeout exist; `--no-run` is the only "save without executing". |

**Conclusion:** our local-orchestration design is not unusual — it is the same
shape as the most-installed tool in this space. We were not lacking an
architecture; we were lacking working source delivery (now fixed) and artifact
publication (Steps 4-5, still open).

## 8.4 Platform facts that constrain the design (verified)

- One code file per kernel (`code_file`); auxiliary code must arrive via a
  dataset. Our single-zip-in-a-dataset design is therefore required, not a
  preference.
- `/kaggle/input` is read-only; `/kaggle/working` does not persist between
  sessions, so installs are per-run.
- Kaggle image is **Python 3.13**; the laptop is 3.12. Pins cannot be shared.
- No API to re-execute an existing version — a run always implies a push.

---

# PART 9 — v7: verified against real Kaggle hardware

A real run was executed end to end on Kaggle (market `ca_sedar`, company AAPL),
using the saved credentials and the account's own quota. Result: **the pipeline
completed on Kaggle.**

## 9.1 Proof it works

| Evidence | Value |
|---|---|
| Dataset entries | 226, including `main.py` and the full `operator1/` package |
| Kernel status | `COMPLETE` |
| Log line | `Core imports OK: numpy, pandas, scipy, sklearn` |
| Log line | `Profile saved: /kaggle/working/cache/company_profile.json` |
| Profile content | 63 top-level sections, 114 predictions |
| Exit | `main.py exited with 0` |

This closes the question the plan was opened to answer. Before the fix the
dataset held 2 files; now it holds the source, and the kernel runs it.

## 9.2 Steps 4 and 5 are DONE

`_publish_artifacts()` copies `company_profile.json`, `estimation_coverage.json`,
`data_quality_report.json` and `report/` into `cache/`, allowlisted so a remote
run cannot overwrite `dashboard_state.json` or `analysis_history.json`.
`dashboard._report_base_dir()` falls back to the newest Kaggle artifact
directory. Verified against the real artifacts: `cache/company_profile.json` is
now the profile from the Kaggle run (63 sections, identity
"Apple CDR (CAD Hedged)").

## 9.3 Four bugs that only the live run could expose

None were reachable from a local run or the unit suite.

1. **`file_pattern="*"`** is not a valid regex ("nothing to repeat"). Every
   `kernels_output` call raised `ValueError` and the enclosing `except`
   swallowed it, so artifacts never arrived and only logs came back.
2. **`_publish_artifacts` looked in the wrong directory.** The kernel writes to
   `/kaggle/working/cache`, so results sit at `<artifacts>/cache/...`, not the
   artifact root. It published nothing and looked like it worked.
3. **`TypeError: must be real number, not dict`** — `MonteCarloResult`
   `.survival_probability` is a `dict[str, float]` but was logged with `%.4f`.
   logging swallows the formatting error, so the message was simply never
   printed. (Note `FrequencyResult.survival_probability` is a `float`, so the
   same field name two lines away is fine.)
4. **`pid_controller` was missing the `available` flag** the schema requires —
   the only one of the eight optional sections without it.

Also hardened: `generate_all_reports` no longer lets one tier's failure (premium
needs `quantstats`/`mplfinance`) destroy the basic and pro reports, which is how
the live run produced no markdown report at all.

## 9.4 Still open

- **Root cause of the report-tier failure is not identified.** The isolation and
  the diagnostic message are fixed; the actual `bool` value needs `quantstats`
  or `mplfinance`, neither installed on the laptop. The next live run will name
  the tier and the type.
- Steps 6-8 (Kaggle health check, fingerprint compare, settings rows) remain.
- `enable_gpu`/`enable_tpu` are hardcoded `False` and no `acc` is passed, so no
  GPU is ever requested. This is why `fit_lstm`/`fit_transformer` fall back on
  Kaggle. Worth requesting `NvidiaTeslaT4` once a CPU run is the baseline.
- Numeric parity with local runs is not guaranteed (Kaggle is 3.13, laptop 3.12).

## 9.5 Credentials

The user authorised use of the saved Kaggle credentials and quota for this work
and will rotate them afterwards. No key value was printed at any point; the
dataset carries them in `kaggle.env`, which stays inside the private dataset.

---

# PART 10 — v8: the models Kaggle exists for now actually run

The stated purpose of this whole effort was the models the laptop cannot run.
They run now, and getting there exposed that two of them had never run anywhere.

## 10.1 The answer

A probe kernel (`"mode": "probe"`) runs `python -m operator1.model_probe` on
Kaggle after the same install-and-verify step, and writes
`/kaggle/working/cache/model_probe_report.json`.

Final measured result:

```
model_probe self-fingerprint: 48462ea448bda71c (604 lines)
wrote .../model_probe_report.json: 26 models, 0 failure(s), torch=yes

torch_available: True
registry_size: 26
ok: 26
failures: 0
skipped_by_dependency: []
```

| Model | Before | Now |
|---|---|---|
| `fit_lstm` | never ran (fell back, locally and on Kaggle) | **ok, 10.89s, reproducible** |
| `fit_transformer` | never ran (fell back) | **ok, 5.53s, reproducible** |
| `run_sensitivity_analysis` | too slow locally | ok |
| `run_monte_carlo` | ok | ok (76.6s) |
| 22 others | ok | ok |

## 10.2 Why they had never run: it was our harness, not the models

`fit_lstm` and `fit_transformer` take a plain `np.ndarray`. They were registered
under `_CACHE_MODELS`, so the probe handed them a DataFrame, and
`float(np.std(frame))` raised:

```
cannot convert the series to <class 'float'>
@ forecasting.py, line 1192, in fit_lstm
```

With torch installed, that looked exactly like a model defect. It was a wrong
input shape in the registry. They are now in `_SERIES_MODELS`.

This is the single most useful thing the live pixels bought: the local machine
could only ever report "no torch, fallback", which is indistinguishable from
"broken". Only a machine with torch could reveal that the model was being fed
the wrong thing.

## 10.3 What each round of live runs found

Not one of these was reachable from the laptop:

| # | Finding | Fix |
|---|---|---|
| 1 | probe gated on `ANTHROPIC_API_KEY`, failed before running a model | secrets not required in probe mode |
| 2 | report write `FileNotFoundError` after all 23 models succeeded | create the output parent dir |
| 3 | `used_fallback` marked 8 healthy models as skipped (`fitted` defaults False) | judge from metrics only |
| 4 | `used_fallback` missed `fit_lstm`, which records no error at all | compare against `EXPECTED_MODEL_NAME` |
| 5 | fit_lstm/transformer fed a DataFrame | move to `_SERIES_MODELS` |
| 6 | `_fit_linear_fallback` called `.reshape()` on a Series, so the fallback failed too | `np.asarray` first |
| 7 | `SEED_SENSITIVE` omitted both torch models | added (found by the table-vs-reality test) |

Findings 3 and 4 were opposite errors in the same function, found one run
apart. That is the argument for the probe CLI rather than trusting a local
paraphrase of remote behaviour.

## 10.4 Still open

- `fit_transformer` reports `seed_sensitive: False` while `fit_lstm` reports
  True. Both seed `torch.manual_seed`. The transformer trained but did not vary
  with the seed, which may be legitimate (deterministic architecture, or early
  stopping swallowing the initialisation) or may indicate the seed is not
  reaching the model. Not resolved; recorded rather than guessed.
- The pipeline's own LSTM path is `fit_batched_lstm`, not `fit_lstm`. The
  batched path logged "fewer than 2 valid variables, skipping" on a real run,
  which is a data-sufficiency question, not a dependency one.
- GPU is still never requested (`enable_gpu: False`, no `acc`), so all of this
  ran on CPU.
