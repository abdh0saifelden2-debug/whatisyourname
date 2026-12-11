# Kaggle requirements — the complete list, from the docs and the validator

Every rule below is sourced, not assumed. Sources, in order of authority:

1. **SDK validator** (`KaggleApi.kernels_push` / `dataset_create_new`) — the code
   that actually rejects an upload. Its `raise ValueError(...)` messages *are* the
   hard requirements.
2. **`Kaggle/kaggle-cli/docs/kernels_metadata.md`** — the file the CLI itself
   links to for the kernel schema.
3. **`Kaggle/kaggle-cli/docs/datasets_metadata.md`** — the dataset schema.
4. **`kaggle datasets init` / `kaggle kernels init`** — the generated templates.
5. Observed behaviour on this account.

---

## PART 1 — Kernel (notebook) metadata: required vs optional

From `docs/kernels_metadata.md` + the SDK validator:

| Field | Required | Rule | Our value |
|---|---|---|---|
| `id` | **yes** (or `id_no`) | `owner/slug`; if both given, `id_no` wins | `abduk5/operator1-pytest` ✅ |
| `id_no` | alt | numeric kernel id | absent (fine) |
| `title` | **yes for new kernels** | **≥ 5 characters** (SDK), validated | `operator1 pytest` ✅ |
| `code_file` | **yes** | path relative to the metadata file; **must exist** | `run.py` ✅ |
| `language` | **yes** | one of `python`, `r`, `rmarkdown` | `python` ✅ |
| `kernel_type` | **yes** | one of `script`, `notebook` | `script` ✅ |
| `is_private` | no | defaults **`true`** | `true` ✅ |
| `enable_gpu` | no | defaults **`false`** | `false` ✅ |
| `enable_internet` | no | defaults **`false`** — *must be set true to pip install* | `true` ✅ |
| `enable_tpu` | no | defaults `false` | `false` ✅ |
| `machine_shape` | no | e.g. `NvidiaTeslaT4`, `NvidiaL4`, `TpuV5E8`; `""` = none | `""` ✅ |
| `docker_image_pinning_type` | no | if set, one of `original`, `latest` | absent ✅ |
| `dataset_sources` | no | list of `owner/dataset-slug` | `["abduk5/operator1-tests"]` ✅ |
| `competition_sources` | no | list of competition slugs | `[]` ✅ |
| `kernel_sources` | no | list of `owner/kernel-slug` | `[]` ✅ |
| `model_sources` | no | `owner/model/framework/variation/version` | `[]` ✅ |

### The rule I was violating

> **"A kernel slug is always the title lowercased with dashes (`-`) replacing
> spaces."**

So `title` and `id` are **coupled**, not independent. Our current pair
(`title: "operator1 pytest"`, `slug: "operator1-pytest"`) satisfies it by
construction — verified by assertion. Any future title with a timestamp, or any
slug that is not the title's slugified form, breaks the invariant.

### Renaming

> "If you wish to rename your kernel, you may change the title … However, you
> will need to update the `id` as well **AFTER** the rename is complete."

Two-step: rename first, then update `id`. Doing both at once fails.

### Hard limits

- **Client-side validator runs before upload** — a bad `language`, missing
  `code_file`, or a 4-character title is rejected locally, no network call.
- **`enable_internet` defaults to false.** Our kernel installs `pytest` and
  `requirements-kaggle.txt` at runtime, so `true` is mandatory, not cosmetic.
- **`timeout`** (`kaggle kernels push -t`) limits run seconds, capped by "the
  global maximum". The maximum is not stated in the docs we can reach.
- **`docker_image_pinning_type`** only matters if you pin; we do not.

---

## PART 2 — Dataset metadata: required vs optional

From `docs/datasets_metadata.md` + the validator. Two different rule sets: `create`
vs `version`.

### `kaggle datasets create`

| Field | Required | Rule (exact) |
|---|---|---|
| `title` | **yes** | **6–50 chars** |
| `id` | **yes** | `owner/slug`; **slug 3–50 chars** (docs) / **6–50** (SDK validator) |
| `licenses` | **yes** | **exactly one** entry; only `name` is read |
| `subtitle` | no | **if present: 20–80 chars** |
| `description` | no | free text |
| `resources[]` | no | `path`, `description`, `schema.fields[]{name,description,type}` |
| `keywords[]` | no | must be an existing Kaggle tag; unknown tags are silently skipped |
| `id_no` | no | if both `id` and `id_no`, `id_no` wins |

**Conflict worth knowing:** docs say slug **3–50**, the SDK validator rejects
`< 6`. The stricter (SDK) rule wins in practice — `operator1-tests` (15) is safe.

### `kaggle datasets version`

| Field | Required | Rule |
|---|---|---|
| `id` or `id_no` | **yes** | must own the dataset |
| `subtitle` | no | if present, 20–80 |
| `description` | no | free text |
| `resources`, `keywords` | no | as above |
| `title`, `licenses` | **not needed** on a version | create-only |

Template defaults are **rejected**: `"INSERT_TITLE_HERE"` /
`"INSERT_SLUG_HERE"` raise *"Default slug detected, please change values"*.

### Licenses (exact accepted names)

`CC0-1.0`, `CC-BY-SA-3.0`, `CC-BY-SA-4.0`, `CC-BY-NC-SA-4.0`, `GPL-2.0`,
`ODbL-1.0`, `DbCL-1.0`, `copyright-authors`, `other`, `unknown`, `CC-BY-4.0`,
`CC-BY-NC-4.0`, `PDDL`, `CC-BY-3.0`, `CC-BY-3.0-IGO`, `US-Government-Works`,
`CC-BY-NC-SA-3.0-IGO`, `CDLA-Permissive-1.0`, `CDLA-Sharing-1.0`,
`CC-BY-ND-4.0`, `CC-BY-NC-ND-4.0`, `ODC-BY-1.0`, `LGPL-3.0`, `AGPL-3.0`,
`FDL-1.3`, `EU-ODP-Legal-Notice`, `apache-2.0`, `GPL-3.0`.

We use `CC0-1.0` ✅. **Note for this repo:** these are *dataset* licences. Our
code is Apache-2.0 and is being uploaded as *data* into a private dataset — that
is a distribution question, not a metadata one, but it is worth stating.

### `dir_mode` — the behaviour behind my staging bug

`kaggle datasets create -r {skip,zip,tar}`:

> `"zip"` - **compressed upload**; `"tar"` - uncompressed upload; `"skip"` - ignore

"Compressed **upload**" — the archive is a transport detail. The stored dataset is
the file tree. Confirmed empirically: `kaggle datasets files abduk5/operator1-tests`
lists `config/…`, not a single `.zip`. A kernel must therefore read the **mounted
directory**, not look for an archive.

---

## PART 3 — Runtime environment requirements

Not metadata; these are what a kernel must cope with.

| Requirement | Value / rule |
|---|---|
| Mount path | `/kaggle/input/<slug>` **or** `/kaggle/input/datasets/<owner>/<slug>` — search, do not assume |
| Writable dir | `/kaggle/working` (mounts are read-only; pytest writes `__pycache__`) |
| Python | 3.13 in the current image (Colab base) |
| Preinstalled | numpy, pandas, scipy, sklearn, matplotlib, plotly, torch, **pytest** (see below) |
| Internet | off unless `enable_internet: true` — required for `pip install` |
| Accelerator quota | `kaggle quota` → GPU 30 h/wk, TPU 20 h/wk; ours: **0 used** |
| Logs | `kernels_logs` → **JSON array** of `{stream_name, time, data}` — decode it |
| Outputs | `kernels_output` → files from `/kaggle/working` only |
| Session lifetime | capped (hours); long installs eat the budget |
| Cancel | **cannot** cancel a CLI-pushed kernel; **delete** it instead |

### pytest is in the image

`Kaggle/docker-python` has `tests/test_pytest.py`, which runs
`pytest /input/tests/test_pandas.py`. So pytest ships in the image; our explicit
`pip install pytest` is belt-and-suspenders, not a requirement.

---

## PART 4 — Lifecycle requirements (state machine)

```
datasets:  create ──► processing ──► ready
                                      └─► version ──► processing ──► ready

kernel:    push(no_run=True)  ──► version saved, NO session
           push(no_run=False) ──► version saved + session requested
                                     session: QUEUED ─► RUNNING ─► COMPLETE | ERROR
                                                                  └► CANCEL_ACKNOWLEDGED
```

| Rule | Evidence |
|---|---|
| A new **slug** is a new notebook; the same slug is a new **version** | `kernels list` showed one object per slug |
| `QUEUED` is a queue position, not progress and not an error | empty log + `output=[]` while QUEUED |
| Killing the local client cancels the queued session | we observed `CANCEL_ACKNOWLEDGED` after `pkill` |
| Push spacing matters: rapid pushes on one account end mostly QUEUED | community ops log |
| One slug per purpose; upload and run are **versions**, not slugs | this file |

---

## PART 5 — Compliance audit of what we actually push

Run against the real writers (`_write_tests_dataset_metadata`,
`_write_tests_kernel_metadata`):

```
DATASET   title 6-50 ................ PASS (16)
          slug 6-50 ................. PASS (15)
          exactly one license ....... PASS
          license in documented set .. PASS (CC0-1.0)
          subtitle absent-or-20-80 ... PASS (absent)
          description present ....... PASS
          no template defaults ...... PASS

KERNEL    title >= 5 ................ PASS (16)
          language valid ............ PASS (python)
          kernel_type valid ......... PASS (script)
          code_file exists .......... PASS (run.py)
          slug == title slugified ... PASS
          dataset_sources owner/slug  PASS
          enable_internet true ...... PASS (required for pip)
```

**Result: fully compliant.** The two failures this investigation found were not
metadata problems — they were *slug-per-attempt* (creating notebooks instead of
versions) and *staging looking for a zip* (datasets are stored expanded).

---

## PART 6 — What is still unverified

- The **global maximum run time** is referenced by the CLI but not stated in any
  reachable doc. Fetch it from the notebook settings UI when the browser bridge is
  available, rather than quoting a number.
- Whether our kernel's `ERROR`-on-a-`no_run`-version (observed earlier) is
  documented behaviour or an artefact. The community facade treats "no session
  yet" as `QUEUED`; we have not confirmed which is authoritative.
- Dataset **size quotas** (per-account private storage) are not in these docs.
  Our bundles are ~17 MB each, far below any plausible limit, but the exact
  figure is not verified here.