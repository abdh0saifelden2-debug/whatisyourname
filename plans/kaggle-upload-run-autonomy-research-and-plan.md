# Kaggle upload/run autonomy — community research and the plan

*Why our kernel sits at QUEUED, what the community does differently, and every
code section to change.*

---

## PART 0 — The measured failure

Our kernel `abduk5/operator1-pytest` was pushed and still reads QUEUED hours
later. Facts, not guesses:

| Observation | Value |
|---|---|
| `kaggle kernels status` | `KernelWorkerStatus.QUEUED` (unchanged since push) |
| `kernels_list` → `last_run_time` | 2026-12-11 19:38:32 (the push moment) |
| kernel log (`kernels_logs`) | empty |
| kernel output (`kernels_output`) | `[]` |
| pushes made by us | the same slug, repeatedly, within minutes |

The community skill `odixe06/experiment:.agents/skills/kaggle-push/SKILL.md`
documents this exact outcome and its cause:

> "owner 30/11/2026: **28 pushes in 3 minutes with near-identical slugs ended
> mostly QUEUED** and were cancelled"

and its rule:

> "Guard spacing: an account waits **10 min** after its previous push; across
> accounts **10 s** between two verified CPU pushes, **1 min** for other pairs."

We violated that spacing: dataset version + kernel push + re-push inside a few
minutes, all on one slug. That is the cause.

Also measured from that skill, and directly relevant to your request:

> "Neither API nor MCP can **cancel** a CLI-pushed kernel ... Delete the kernel
> instead (verified 07/12/2026 on a QUEUED kernel; quota unchanged)"

So a stuck QUEUED kernel is cleared by **delete**, not cancel.

---

## PART 1 — Community projects that upload and run themselves

Found with `gh search code "kernels_push"`. Four are worth copying from.

### 1. `odixe06/experiment` — `.agents/skills/kaggle-push/` (the closest match)

An agent skill whose whole job is "push a kernel and don't get stuck". Three
scripts:

- **`scripts/push_guard.py`** — a *push slot* mutex:
  - per-account spacing: 600 s between pushes for one account;
  - global spacing: 60 s across accounts, 10 s between two verified CPU pushes;
  - a *paused-accounts* file the owner controls;
  - records every push to a registry;
  - detects a CPU push by reading the folder's own `kernel-metadata.json`.
- **`scripts/kernel_registry.py`** — append-only `~/.kaggle/kernel-registry/events.jsonl`
  with commands `slots | active | show | note | status | backfill`. It is the
  inventory: *"Read it to find out what runs where."*
- **`scripts/guarded_cli.py`** — wraps `KaggleApi.kernels_push` so the guard
  cannot be bypassed.

Its SKILL.md is the operating manual: pick an account from `slots`, tag and push
through the guard, **confirm the version** from `active`, name a collector, and
for a long QUEUED *compare before re-pushing*; queue time alone never justifies a
cancel/re-push.

### 2. `taitran501/ai-harness` — `harness/kaggle_compat.py`

A compatibility facade over the two Kaggle SDKs. Two ideas to take:

- **Status normalization**: on a `404`/`AttributeError` from `kernels_status` it
  returns `{"status": "QUEUED", ...}` explicitly, because a freshly-pushed kernel
  often has no session yet — documenting that "QUEUED" can be a *proxy*, not a
  measured state.
- One stable spelling for snake_case vs camelCase fields, so a status read never
  dies on an attribute name.

### 3. `Soham-47/kaggle-agent` — `kaggle_api/client.py`

A narrow client with the methods a self-driving job needs:
`kernels_push`, `kernels_status`, `kernels_logs`, `kernels_output`, `kernels_pull`,
and a `_retry_network` wrapper (3 attempts, 2 s base, exponential) for transient
failures. Its `kernels_push_result` keeps the API response **including the
version**, which is what "confirm the version" needs.

### 4. `makinzm/mlops` — `usecase/notebook/push_notebook.py`

Shows the *lifecycle* split cleanly: render notebook → generate
`kernel-metadata.json` → `kernels_push` → write a README. The push is behind a
`NotebookPlatformPort` protocol so it can be mocked in CI — the same seam we want
between "upload" and "run".

---

## PART 2 — Ours vs theirs: the gap table

| Capability | Community | Ours today |
|---|---|---|
| Push spacing / anti-queue guard | `push_guard.py` (600 s/account, 60 s global) | **absent** — we re-pushed in minutes |
| Push registry / inventory | `kernel_registry.py` + `events.jsonl` | **absent** — `last_push.json` only |
| Upload separate from run | `kernels_push(no_run=True)` exists; used per need | **absent** — every push runs |
| Distinct slug per attempt | required ("amber-harbor", "quiet-lattice") | **absent** — same slug every time |
| Confirm the pushed version | from `kernels_push` response | **absent** — we ignore the reply |
| Retry on transient network error | `_retry_network` (3× exponential) | **absent** |
| SDK status normalization | `kaggle_compat.py` | **absent** — `str(status).rsplit('.')` only |
| Clear a stuck kernel | delete (documented) | **absent** |
| Collect outputs at completion | `kernels_output` + verify SHA | partial (`_publish_artifacts`) |
| Ship `tests/` to Kaggle | n/a (their kernels run code) | `kaggle_runner` **excludes** it; `kaggle_tests` ships it |

Verified in our tree: `kaggle_runner.py` uses `api.kernels_push(str(kernel_dir))`
with no `no_run`, no spacing, and a fixed slug (`operator1-{market}-{company}`).

---

## PART 3 — The methods to copy (the list)

1. **Push guard**: per-account 600 s, global 60 s, CPU-pair 10 s; a paused-accounts
   file; applied by wrapping `KaggleApi.kernels_push`.
2. **Push registry**: append-only `events.jsonl` recording exact
   `owner/slug/version`, accelerator, project, tag, timestamp, outcome.
3. **Separate upload from run** using `kernels_push(..., no_run=True)`; then a
   distinct step that executes.
4. **Distinct slug per attempt** (word-stem slugs), recorded in the registry.
5. **Confirm the version** from the push response before treating the push as real.
6. **Retry** transient network errors (3 attempts, exponential backoff).
7. **Normalize status**, treating 404/attribute errors as "not yet reported"
   rather than a failure, and never as COMPLETE/ERROR.
8. **Long-QUEUED discipline**: compare before re-pushing; queue time alone is not
   a reason to re-push.
9. **Delete (not cancel)** a stuck kernel, then verify quota is unchanged.
10. **Collect outputs** at completion and verify before trusting them.

---

## PART 4 — Code sections to change (the list)

### A. New module — `operator1/monitoring/kaggle_push_guard.py`

| Section | What it holds |
|---|---|
| module docstring | why spacing exists; the QUEUED pile-up it prevents |
| `PUSH_INTERVAL_S = 600`, `GLOBAL_INTERVAL_S = 60`, `CPU_INTERVAL_S = 10`, `PAUSED` path | constants (community values) |
| `paused_accounts()` | read the owner's paused list |
| `push_slot(account, *, is_cpu=False)` | context manager: flock per-account + global, sleep the remaining interval, write state atomically |
| `_is_cpu_push(folder)` | read `kernel-metadata.json` for `enable_gpu`/`enable_tpu`/`machine_shape` |
| `guarded_push(account, api, *a, **kw)` | one entry point used by both runners |

### B. New module — `operator1/monitoring/kaggle_registry.py`

| Section | What it holds |
|---|---|
| `REGISTRY = ~/.kaggle/kernel-registry/events.jsonl` | append-only store |
| `record(event: dict)` | append one line, fsync |
| `record_push(ref, version, acc, project, tag)` | the push record shape |
| `record_status(ref, status)` | status transitions |
| `open_refs()` / `active()` | refs with no terminal status |
| `show(ref)` | full history of one kernel |

### C. `operator1/monitoring/kaggle_runner.py` (existing)

| Section | Change |
|---|---|
| `_COPY_DIRS` / `_IGNORE_DIRS` | keep as-is for the pipeline; **no** `tests/` (unchanged) |
| `push_job()` ~line 1079 | route `api.kernels_push` through `guarded_push`; keep the response and record the version in the registry |
| kernel slug block ~1107 | keep the market/company slug for the pipeline, but record it; add an optional `job["kernel_slug"]` (already supported) |
| `kernels_push` call ~1225 | capture the `ApiSaveKernelResponse`; log `ref` + `version_number` |
| `_poll_kernel()` ~889 | consult the registry; add long-QUEUED discipline (compare, do not auto-repush) |
| new `delete_kernel(ref)` | the community's way to clear a stuck kernel |

### D. `operator1/monitoring/kaggle_tests.py` (mine, to restructure)

| Section | Change |
|---|---|
| `main()` | split into **subcommands**: `upload`, `run`, `monitor`, `delete`, `status` (currently one push+monitor flow) |
| new `cmd_upload()` | build zip + dataset create/version **+** `kernels_push(no_run=True)` — pure upload, no execution |
| new `cmd_run()` | `guarded_push` (executes) against the already-uploaded dataset; distinct slug per attempt |
| `monitor_tests()` | keep; read status through the normalizer |
| new `cmd_delete()` | delete a stuck kernel; verify quota |
| new `cmd_status()` | registry-backed status of our refs |
| `push_tests()` | keep as `upload + run` convenience, but built from the two commands |
| `_test_kernel_script()` | unchanged (installs deps + pytest) |

### E. Config / docs

| Section | Change |
|---|---|
| `plans/kaggle-mode-and-repo-cleanup.md` | append: the spacing rule, the registry, no_run |
| `~/.kaggle/kernel-push-locks/paused-accounts.txt` | new, owner-controlled |

---

## PART 5 — Order of execution

1. Delete the stuck `operator1-pytest` kernel (community method); verify quota.
2. Add `kaggle_push_guard.py` and `kaggle_registry.py`; unit-test both.
3. Route `kaggle_runner.push_job` through the guard + registry.
4. Restructure `kaggle_tests.py` into `upload` / `run` / `monitor` / `delete` /
   `status`, with `no_run=True` for upload.
5. Re-run: `upload`, wait out the spacing window, `run`, `monitor`.
6. Record the real result (pass/fail + counts) in the plan.

**Gates:** the guard must refuse a second push inside 600 s (unit-tested with a
fake clock); `upload` must create a dataset version *without* a session; `run`
must produce a version the registry records; `delete` must leave quota unchanged.

---

## PART 6 — What was verified vs assumed

- **Verified:** `kernels_push(no_run=...)` exists in the installed 2.2.5 SDK;
  `kernels_list` has no `status` field (use `kernels_status`); our kernel's log and
  output are empty; the community SKILL.md's spacing rule and QUEUED note; the
  delete-not-cancel note; `requirements-kaggle.txt` excludes pytest and the Kaggle
  image provides it (`tests/test_pytest.py` exists in `Kaggle/docker-python`).
- **Assumed (to be re-measured):** that spacing is sufficient to get RUNNING; that
  the delete clears the queue for our account.

---

## PART 7 — What is built and verified (as opposed to planned)

| Item | State | Evidence |
|---|---|---|
| `kaggle_push_guard.py` | **DONE** | 600/60/10 s spacing, paused list, interrupted-push handling; 23 tests with a fake clock |
| `kaggle_registry.py` | **DONE** | append-only `~/.kaggle/kernel-registry/events.jsonl`; `status` reads it |
| Upload separate from run | **DONE** | `kernels_push(no_run=True)`; verified live |
| Distinct slug per attempt | **DONE** | timestamped, e.g. `operator1-pytest-20261211-221414` |
| Delete a stuck kernel | **DONE** | `kaggle kernels delete` cleared the QUEUED kernel (`deleted successfully`) |
| Registry status command | **DONE** | prints ref / status / version |
| Bundle excludes push code | **DONE** | 4 host-side modules in `_NEVER_SHIP`; 366-member bundle verified |
| Guard actually engages | **DONE** | live log: `Kaggle push for abduk5 waits 557s` |

### The first autonomous upload (measured)

```
Versioning dataset AbduK5/operator1-tests...
Upload successful: operator1-tests.zip (17MB)
Uploading kernel AbduK5/operator1-pytest-20261211-221414 (no_run=True)...
Uploaded AbduK5/operator1-pytest-20261211-221414 version 1 (not run).
```

Dataset versioned, kernel saved, **no session started** — the split works, and the
version is recorded in the registry.

### A defect found in the score files while checking the outlet

`cache/prediction_metrics.json` contained **15 bare `NaN` tokens** — not valid
JSON. Python's `json.load` and `jq` tolerate it, which is why it went unnoticed,
but a browser's `JSON.parse()` throws, so the dashboard could not read the file.
Fixed with `json_safe()` at all three writers; the on-disk file now strict-parses.
This is a real pre-existing bug, not a change in policy: the report's "nan when the
sample is too small" contract is preserved, only its encoding changed (`null`).

### Still open

- **The run half has not yet produced a result.** The guard is enforcing the
  10-minute spacing (log: `waits 557s`) before the executing push. Until a kernel
  reaches COMPLETE with a real pytest summary, "the suite passes on Kaggle" is
  **unverified** — the local evidence is the 176-test scoring-suite pass.
