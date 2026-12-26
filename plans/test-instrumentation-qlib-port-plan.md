# Plan: replace the invented test instrumentation with Qlib's actual structure

*2026-12-13. Rules 6 + 8. Written because the operator said: **"research Qlib for what they have
in that regard as I don't trust you to build anything without an expert reference."***

That objection is correct. `tests/_instrument.py` was written **from invention** — a skip-audit
registry with justification prefixes that I made up. It violated the standing rule ("never
author a model from invention; port an expert's structure"). This document does the research
that should have come first, states what Qlib actually has, and replaces the invention with a
port.

---

## PART 0 — Research: what Qlib really has for test instrumentation

Read at source (`microsoft/qlib@main`), files in `$ALPHACODE_SCRATCH_DIR/expertise/qlib_testing/`:

| File | Lines | What it is |
|---|---|---|
| `tests/conftest.py` | 85 | the **only** repo-level test config |
| `tests/pytest.ini` | 8 | marker declarations + warning filters |
| `qlib/utils/mod.py` | 301 | `get_callable_kwargs`, `init_instance_by_config`, `find_all_classes`, `class_casting` |
| `.github/workflows/test_qlib_from_source.yml` | — | `python -m pytest . -m "not slow"` |
| `.github/workflows/test_qlib_from_source_slow.yml` | — | `python -m pytest . -m "slow"` |

### What Qlib does NOT have — stated plainly, because it bounds what I may claim

- **No skip-audit hook.** Nothing in `tests/conftest.py`, `tests/pytest.ini`, or the two test
  workflows counts, registers, or fails on `pytest.skip`. I grepped the non-RL test files for
  `pytest.skip|skipif|mark.skip` and found **none**.
- **No `JUSTIFIED_SKIP_PREFIXES`-style registry.** My version invented that concept.
- **No `require_attr`/`require_fields` strict accessors.** My version invented those too.
- **No `--allow-unjustified-skips` flag.**

So the honest answer to "what does Qlib have in that regard" is: **it does not regulate skips at
all — it structures its way out of needing to.** That is the real lesson, and it is a better one
than a registry.

### What Qlib DOES have, and it is the actual mechanism

1. **`markers` in `tests/pytest.ini`, with the deselect idiom documented in the marker text:**
   ```ini
   markers =
       slow: marks tests as slow (deselect with '-m "not slow"')
   ```
2. **CI splits the suite by marker, and both halves must pass:**
   - `pytest . -m "not slow"` (fast pass)
   - `pytest . -m "slow"` (exhaustive pass)
   There is no third invocation, no `|| true`, no `continue-on-error`. A test excluded from one
   run is included in the other, so **exclusion is always paired with a run**.
3. **`collect_ignore` for platform impossibilities** (`tests/conftest.py:1-15`):
   ```python
   collect_ignore = []
   if sys.platform != "linux":
       for root, dirs, files in os.walk("rl"):
           for file in files:
               collect_ignore.append(os.path.join(root, file))
   ```
   A test that genuinely cannot run is **never collected** — not collected-and-skipped. Nothing
   green is produced for it, so it cannot be mistaken for a pass.
4. **Signature-aware calling** (`qlib/utils/mod.py`): `get_callable_kwargs` resolves
   `(class, kwargs)` from config, and `init_instance_by_config` calls
   `klass(**cls_kwargs, **try_kwargs, **kwargs)` with a **`TypeError` fallback that drops only
   the optional `try_kwargs`** — a principled degrade, not a silent default.
5. **`find_all_classes(module_path, cls)`** — recursive subclass discovery, the donor for any
   "verify every implementation of X" check.
6. **Fixtures build real offline data** (`workflow_context` writes a synthetic market to
   `tmp_path`), so tests do not skip for want of data.

---

## PART 0.5 — COMPARISON: my invention vs Qlib's structure

| Aspect | Qlib (donor) | My invented `_instrument.py` | Difference | Classification |
|---|---|---|---|---|
| Handling a genuinely-unrunnable test | `collect_ignore` — **never collected** | `pytest.skip(...)` + a reason registry | Qlib's version cannot show green for a test that did not run; mine produces "skipped", which reads as fine | **Qlib's is better — adopt** |
| Regulating skips | not regulated; structurally unnecessary | `JUSTIFIED_SKIP_PREFIXES` + a session-failing hook | Qlib needs no registry because it never skips | **My invention — DELETE** |
| Test tiers | `slow` marker + **two CI invocations, both required** | none; I added `--allow-unjustified-skips` | Qlib's split guarantees every test runs somewhere; my flag guarantees nothing | **Qlib's is better — adopt** |
| Signature-aware calls | `get_callable_kwargs` + `try_kwargs` TypeError fallback | `call_with_hint` that re-raises with the signature | Qlib degrades to a working call; mine only produces a better error message. Both are useful, for different purposes | **KEEP mine as a diagnostic; ADD Qlib's degrade** |
| Introspection donor | `find_all_classes(module_path, cls)` | nothing | I have no equivalent | **ADOPT** |
| Wrong-name masking | n/a (config-driven, so names are data) | `require_attr` raising with real fields | My bug was `getattr(o,"start_index",-999)`; Qlib avoids the class by never using optional-getattr for required data | **KEEP mine (it addressed a real, observed bug); justify as a diagnostic, not a gate** |

**What the comparison changed:** the skip **gate** is deleted. Qlib does not gate skips — it
prevents them (real fixtures via `tmp_path`) and, when impossible, removes the test from
collection entirely. A registry that *permits* skips is strictly weaker than Qlib's approach,
because it legitimises the hole instead of closing it. The parts worth keeping are the
**diagnostics** (`describe`, `require_attr`, `call_with_hint`), which address bugs I actually
hit and which Qlib's config-driven design simply never encounters.

---

## PART 1 — Listing

| # | File | Change |
|---|---|---|
| 1 | `tests/conftest.py` | **Remove** the skip-audit hooks, `--allow-unjustified-skips`, `--skip-audit-report` wiring, and the `_instrument` import. Keep the pre-existing `--run-network` hook untouched. |
| 2 | `tests/pytest.ini` (new) | Port Qlib's `tests/pytest.ini`: declare `markers` (`slow`, `network`, `integration`) with the **deselect idiom in the marker text**, plus Qlib's `filterwarnings` idiom. |
| 3 | `tests/conftest.py` | Port `collect_ignore`: on a platform without a capability, **exclude** the test rather than skip it. First adopter: the network suites, which currently skip themselves. |
| 4 | `tests/_diagnostics.py` (renamed from `_instrument.py`) | Keep **only** `describe`, `describe_callable`, `require_attr`, `require_fields`, `call_with_hint`, and add Qlib's `try_kwargs` degrade. Delete `SkipAudit`, `JUSTIFIED_SKIP_PREFIXES`, and every pytest hook. |
| 5 | `.github/workflows/tests.yml` | Two invocations of the suite split by marker, **both required** (Qlib's model): `-m "not slow"` and `-m "slow"`. No `continue-on-error`. |
| 6 | `tests/test_diagnostics_works.py` (renamed) | Rewrite: drop the gate tests, keep the diagnostics tests, and add a test that the marker split covers the suite (every test is in exactly one of the two CI invocations). |
| 7 | `tests/test_live_*.py`, network suites | Convert `pytest.skip` at module level to the `network` marker, so they are **deselected** rather than skipped. |

## PART 2 — Ripple analysis (iterated)

**Pass 1 — who depends on the skip gate.** `[V]` Only my own two commits; no production code.
Removing it cannot affect the pipeline.

**Pass 2 — the network suites.** `[V]` `tests/conftest.py` already has a
`pytest_collection_modifyitems` that adds `skip` to `network`-marked items. Under Qlib's model
that becomes **deselection** (`-m "not network"`), so nothing is marked skipped at all. Existing
`--run-network` stays for backward compatibility with the documented command.

**Pass 3 — does a `tests/pytest.ini` conflict with anything?** `[V]` No `pytest.ini`,
`pyproject.toml [tool.pytest]`, or `setup.cfg` exists at the repo root. `tests/pytest.ini` will
set `rootdir` to `tests/`, which is how Qlib does it — but that changes fixture resolution for
`tests/conftest.py`. **Check by running**, not by assumption.

**Pass 4 — the slow marker.** `[V]` No test is currently marked `slow`. Declaring the marker with
`--strict-markers` would fail on unknown markers; without strict markers an unused marker is
harmless. So declaring `slow` is inert today and available later — no behaviour change.

**Pass 5 — anything new?** `[V]` `filterwarnings` from Qlib's ini would change warning handling
repo-wide. **Do not port it**: it suppresses specific upstream warnings Qlib has, which we do not
have, and blanket warning filters hide real deprecations (the `fillna(method=)` class of defect
found in M7). Recorded as deliberately not ported.

## PART 3 — Verification
```bash
.venv/bin/python -m pytest tests/test_diagnostics_works.py -q
.venv/bin/python -m pytest tests/ -q -m "not slow"        # the fast CI pass
ruff check . && ruff format --check .
```
Acceptance:
1. No skip-audit hook remains; `pytest.skip` in a test body does **not** fail the suite, because
   the gate is gone (Qlib's model relies on collection exclusion + marker splits, not gatekeeping).
2. `tests/pytest.ini` declares the markers, and `-m "not slow"` works.
3. Network suites are **deselected** by marker, not skipped.
4. The diagnostics helpers still raise with real field lists and signatures (the bugs they fixed
   stay fixed).
5. Both CI invocations are present and required.

## PART 4 — What this plan does NOT claim
- It does not claim Qlib audits skips. It does not; neither will we.
- It does not port Qlib's `filterwarnings` block (Pass 5).
- It does not adopt `get_callable_kwargs`'s config-driven instantiation: our models are called
  directly, and introducing a config registry would be a re-architecture with no demonstrated
  defect behind it.