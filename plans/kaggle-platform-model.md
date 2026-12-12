# How Kaggle actually works — the platform model, measured

*Written after the account had accumulated 2 datasets and 3 notebooks from my own
mistakes. Every claim here is backed by something observed from the API, the CLI,
or the SDK source — not from assumption.*

---

## PART 1 — The three object types

| Object | Identity | Mutability | Where it lives |
|---|---|---|---|
| **Dataset** | `owner/slug` | immutable **versions**; metadata mutable | mounted read-only at `/kaggle/input/<slug>` |
| **Notebook** (a.k.a. *kernel*) | `owner/slug` | immutable **versions** of code+metadata | not mounted; it *runs* |
| **Session** | ephemeral run of one kernel version | none | consumes accelerator quota |

They are independent. A kernel references a dataset by name; editing either does
not touch the other. **A new slug is a new notebook** — that is the single most
important fact and the one I got wrong.

### Verified

```
$ kaggle datasets list -m
abduk5/operator1-src   ... 2026-12-07   (4 versions)
abduk5/operator1-tests ... 2026-12-11   (1 version)

$ kaggle kernels list --user abduk5
abduk5/operator1-pytest-20261211-221632
abduk5/notebook7dc88293ba
```

Three notebooks exist because **three distinct slugs** were pushed:

| Slug | Why it exists | Correct? |
|---|---|---|
| `operator1-pytest` | first attempt, later deleted (stuck QUEUED) | deleted |
| `operator1-pytest-20261211-221414` | **upload** (`no_run=True`) | wrong: minted a new notebook |
| `operator1-pytest-20261211-221632` | **run** | wrong: minted a new notebook |
| `operator1-src` (dataset) | pipeline bundle | keep |
| `operator1-tests` (dataset) | test bundle | keep |

The right shape is **one** notebook `operator1-pytest` with version 1 = upload,
version 2 = run, version 3 = … Re-pushing the *same* slug creates a **version**,
not a new object.

---

## PART 2 — The kernel lifecycle

```
push(no_run=True)  -> version saved, NO session            (Quick Save)
push(no_run=False) -> version saved + session requested

session:   QUEUED -> RUNNING -> COMPLETE | ERROR
```

Verified from the SDK docstring of `KaggleApi.kernels_push`:

> `no_run (bool): Save a new version without executing the notebook, the
> equivalent of Quick Save in the web UI. The default is to save and run.`

Other verified contracts:

- `kernels_status(kernel)` → status of the **latest** session.
- `kernels_logs(kernel[, version])` → log of a session, or the latest one.
  Returns a **JSON array** of `{stream_name, time, data}` records, not plain text
  (measured on a real kernel).
- `kernels_output(kernel, path)` → files the kernel wrote to `/kaggle/working`.
- `kaggle kernels status <owner>/<slug>[/<version>]` — a version can be named.

**`QUEUED` means "accepted, awaiting a session slot".** It is not an error and not
a measurement of progress. Confirmed: an empty log, `kernels_output = []`, and
`last_run_time` unchanged all coexist with `QUEUED`.

---

## PART 3 — Accelerator quota (checked, because it is the obvious false cause)

```
$ kaggle quota
resource  used   remaining  total   refreshAt
GPU       0.00h  30.00h     30.00h  2026-12-12T00:00:00Z
TPU       0.00h  20.00h     20.00h  2026-12-12T00:00:00Z
```

**Nothing is exhausted.** The long QUEUED is queue contention on Kaggle's side, not
our quota. This matters: it rules out "we are blocked by quota", so the correct
response to QUEUED is *wait*, per the community rule, not re-push.

---

## PART 4 — How datasets are actually stored (the bug I nearly shipped)

`dataset_create_version(folder, dir_mode="zip")` was expected to store the zip.
It **did not**. The dataset root is the *extracted* tree:

```
$ kaggle datasets files abduk5/operator1-tests
README.md
config/canonical_fields.yml
config/scoring_weights.yml
...
```

There is **no `.zip` containing `main.py`** in the dataset. So a kernel that looks
for a source zip under `/kaggle/input` finds nothing.

Compounding it: the listing is **paginated** (`Next Page Token = …`), so
`main.py` and `tests/` do not appear in the first page — the earlier assertion
"no main.py" was itself a pagination artefact, not proof of absence.

### The correct mount path

From a real prior kernel log on this account:

```
/kaggle/input/datasets/<owner>/<slug>/...
```

Note the extra `datasets/` level. Kaggle has used more than one layout, so a
kernel must **search** rather than assume, and must handle the *extracted* form
(directory with `main.py` + `tests/`), not only a zip.

### The fix

`find_and_stage` must accept **both** shapes:

1. a directory containing `main.py` (and ideally `tests/`) — the expanded dataset;
2. a `.zip` containing `main.py` — an older bundle.

and search several depths, because the mount prefix varies. When found as a
directory, **copy** it into `/kaggle/working` (the mount is read-only and pytest
writes `__pycache__`/artifacts).

---

## PART 5 — Mistakes I made, and the rule that prevents each

| Mistake | Cost | Rule |
|---|---|---|
| Timestamped slug per attempt | 2 extra notebooks | **One slug per purpose. Re-push creates a version.** |
| Upload and run as separate *slugs* | split the wrong axis | Split by **`no_run`**, not by slug |
| Assumed dataset stores the zip | kernel would fail to stage | Datasets are **expanded**; accept dir *and* zip |
| Trusted `datasets files` first page | false "no main.py" | The listing is **paginated** |
| Re-pushed inside the spacing window | first kernel stuck QUEUED | 600 s/account guard (already built) |
| Read QUEUED as a problem | nearly re-pushed | QUEUED is a queue, not an error; quota is the thing to check |

---

## PART 6 — The code changes this requires

### A. `operator1/monitoring/kaggle_tests.py`

| Section | Change |
|---|---|
| `_slug_for_attempt()` | **delete**; use the fixed `TESTS_KERNEL_SLUG` |
| `upload_tests()` | keep `no_run=True`, but push `TESTS_KERNEL_SLUG` so it lands as a **version** |
| `run_tests()` | push the **same** slug; the guard spaces it; this becomes version *n+1* |
| `_test_kernel_script()` → `find_and_stage()` | accept an **extracted directory** as well as a zip; copy to `/kaggle/working`; keep the multi-depth search |
| `_status()` | show versions, not just refs |

### B. Object cleanup (owner decision, one command)

| Object | Action |
|---|---|
| `operator1-pytest-20261211-221414` | delete (an upload that was never meant to be its own notebook) |
| `operator1-pytest-20261211-221632` | keep **if** it ever runs; otherwise delete and re-run on the canonical slug |
| `abduk5/notebook7dc88293ba` | not ours; leave alone |
| datasets `operator1-src`, `operator1-tests` | keep both — correct, one per purpose |

### C. Verification

- After the fix: `upload` then `run` must leave **one** notebook at version 2.
- The kernel log must show `staged; tests/ present: True`.
- Only then is "the suite passes on Kaggle" verified.

---

## PART 7 — What is still unverified

- **The kernel has never executed.** Status `QUEUED` since 22:26 UTC.
- Because of the staging bug, a session that *did* start would have failed.
- The browser UI check (to compare UI state with API state) is blocked: the
  Firefox extension is not installed. That is a manual step for the owner:

  1. Open https://addons.mozilla.org/en-US/firefox/addon/alphacode-browser-agent/
  2. **Add to Firefox**
  3. `alphacode browser status`

  With that, I can read the notebook page directly and settle whether `QUEUED` is
  a real queue or an API reporting artefact.
---

## PART 8 -- Measured: a `no_run` version still reports ERROR (nbconvert artefact)

While running the suite I read version 1 (the `no_run=True` upload) and found it
reported `ERROR` with a full traceback:

```
[NbConvertApp] Converting notebook __notebook__.ipynb to html
nbformat.reader.NotJSONError: Notebook does not appear to be JSON:
'"""Kaggle kernel generated by operator1...
```

What this means. A version saved with `no_run=True` is not session-free from the
API's point of view: the kernel object still gets a session record, nbconvert tries
to render a `.py` source as a notebook, fails, and the version reads `ERROR`. The
upload itself succeeded, so the metadata and dataset are fine -- the ERROR belongs
to rendering a version that was never meant to execute.

Evidence it is not a metadata bug, contrary to my first reading:

- the stored metadata is correct: `kernel_type` is `script`, `code_file` is
  `operator1-pytest.py`, `language` is `python`;
- the pipeline runner uses the same `kernel_type: script` and has run;
- the failure is inside `jupyter nbconvert`, i.e. rendering, not our code.

Correct interpretation of `kernels_status`: it reports the latest session.
Addressing a specific version tells an upload's artefact from a real run:

```
v1 (no_run upload) -> ERROR   <- nbconvert artefact, no code executed
```

Rule for the tooling: never treat a `no_run` version's `ERROR` as a test result.
Assert on the version pushed to run, and ignore the upload version's status.

---

## PART 9 -- The correct shape, observed end to end

One notebook, two versions -- which is what the earlier runs should have produced:

```
Uploaded AbduK5/operator1-pytest version 1 (not run).     <- kernels_push(no_run=True)
Kaggle push for abduk5 waits 599s                        <- guard spacing
Pushed AbduK5/operator1-pytest version 2; monitoring.    <- executing push
```

Object count did not grow: the same notebook gained a version. That is the
difference from the three-notebook mistake, and it is now the normal path.

Verified immediately after the push:

```
kaggle kernels status abduk5/operator1-pytest/2
  -> KernelWorkerStatus.QUEUED
```

`QUEUED` at this point is the expected state, not a fault: the version exists and
is waiting for a session slot. The next observable transitions are `RUNNING` then
`COMPLETE` or `ERROR`, and the decisive evidence will be the kernel log showing
`staged; main.py: True tests/: True` followed by a pytest summary.

Not yet verified: the suite result itself.
