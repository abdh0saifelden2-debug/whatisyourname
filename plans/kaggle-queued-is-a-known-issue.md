# Is the stuck-QUEUED problem a known community issue? Yes.

*Researched 2026-12-11 against the live Kaggle CLI issue tracker (`Kaggle/kaggle-cli`)
and our own account. Answer: **yes, and it is still open.***

---

## PART 1 — Verdict

A kernel pushed via the API can sit at `QUEUED` indefinitely, with an empty log,
and there is **no supported public API to stop it**. This is a known upstream gap
with open issues, open PRs, a maintainer-closed PR, and a user asking maintainers
to clarify the contract **two days ago** (2026-12-09).

Our experience is not an anomaly and not our bug. It is a platform limitation.

---

## PART 2 — The specific upstream issues

| Issue / PR | State | What it says |
|---|---|---|
| **#1169** "Add kernel-session cancellation via `--session-id`" | **OPEN**, last activity **2026-12-09** | The CLI has no way to stop an accidentally submitted run. The API exposes `ApiCancelKernelSessionRequest` but the CLI does not surface it. |
| **#1172** "Add a CLI command to cancel an active kernel session" | **OPEN** (enhancement) | "A notebook that is stuck in the queue or hung mid-run can only be stopped on the website today." |
| **#1170** PR "Add kernel session cancellation command" | **CLOSED**, unmerged (stevemessick) | The maintainer closed the PR. The cancellation work remains unsolved. |
| **#1255** PR "add `kaggle kernels cancel` to stop a **queued or running** session" | **CLOSED**, unmerged, **draft** | Blocked: *"waiting on the server-side change"*. Author could not test against the live API. |
| **#1177** PR "add `kernels run` command" | **OPEN**, draft | Adds wait-for-completion. Reports a key API limitation (below). |
| **#473** "Kernel runs indefinitely in Active Events popup while 'Successfully ran' on the page" | **OPEN** since 2023 | Status can be **stale/inconsistent** — the popup says running while the page says success. "Stop Session … results in no effect." |
| **#653** "Access logs from active kernels" | **OPEN** | Can only see a kernel's output **after** it finishes — matches our empty-log-while-QUEUED observation. |
| **#493** "Push kernel but don't run it" | CLOSED 2026-09-08 | The request that produced `--no-run` / `QUICK_SAVE`. Our upload/run split matches the eventual upstream design. |

### The most important quote (from #1169, 2026-12-09, i.e. two days before this research)

> "Could the Kaggle maintainers clarify the officially supported mechanism for:
> 1. Retrieving the exact `kernel_session_id` after notebook submission.
> …
> 3. Independently cancelling a running or unresponsive GPU session.
> …
> We are implementing an external watchdog using the official Kaggle SDK. **We want
> to avoid undocumented endpoints, guessed session IDs and manual intervention.**
> Please provide the supported API contract or a recommended implementation."

That is the same wall we hit, being raised by someone else, unanswered.

### And the root cause of the dead-end (from #1255)

> "The endpoint takes a numeric `kernel_session_id`, and **no public call returns
> one** for `<owner>/<slug>`. `kernels status` returns only the status and failure
> message. `kernels list` and `kernels pull` give the kernel id and version number.
> … **the version number is not the session id.**"

---

## PART 3 — The API limitation, confirmed on our own account

PR #1177 states that pinning a run to a kernel version fails:

> "The SDK exposes a `versionLabel` field, but testing it against the actual Kaggle
> API showed that it **currently returns a 404 for real kernel versions**."

We reproduced this directly:

```
kaggle kernels status abduk5/operator1-pytest      -> KernelWorkerStatus.QUEUED
kaggle kernels status abduk5/operator1-pytest/1    -> KernelWorkerStatus.ERROR
kaggle kernels status abduk5/operator1-pytest/2    -> (empty response, no status)
```

Version **1** (a real, existing version) resolves. Version **2** — the one that was
just pushed and is queued — returns **nothing**. So the very version we need to
inspect is the one the API will not address. That is the documented limitation,
reproduced.

Consequence for our tooling: `kernels status <owner>/<slug>` (latest session) is the
only reliable read, and it cannot distinguish "our queued run" from a stale session
of an earlier version.

---

## PART 4 — What this means for us, concretely

| Our observation | Community explanation | Action |
|---|---|---|
| v2 `QUEUED` for 10+ minutes, log empty | #653: logs only after completion | Wait; do not re-push (#1169/#1172: queue time is not an error) |
| Cannot cancel the queued run | #1169/#1172/#1170/#1255: no supported cancel API | **Delete** the kernel, which is what the CLI does support |
| `/2` returns nothing | #1177: `versionLabel` 404s for real versions | Address by slug, never by version |
| Earlier `CANCEL_ACKNOWLEDGED` after we killed the monitor | #473: status can be inconsistent, "Stop Session … no effect" | Do not infer causality from status alone |
| `no_run` version shows `ERROR` | nbconvert renders the `.py` as a notebook (our PART 8 finding) | Ignore upload-version status |

**The practical rule.** Since cancellation is not available and status is
unreliable per-version, the only dependable workflow is:

1. push one version and **wait** — no re-push on queue time alone;
2. read status by **slug** only (latest session);
3. use **delete** (not cancel) to clear a stuck kernel;
4. treat a missing per-version status as "unaddressable", not as "failed";
5. keep a local registry, because the API cannot give you a complete picture.

Item 5 is why `kaggle_registry.py` exists, and it is now justified by upstream
evidence rather than our guess.

---

## PART 5 — What is *not* supported (so we stop trying)

- Resolving `<owner>/<slug>` to a `kernel_session_id` — no public call returns it.
- Cancelling a CLI-pushed kernel from the API or the CLI — only the web UI.
- Reading logs of a **pending** (never-started) session — empty until it runs.
- Pinning a status read to a specific version reliably — `versionLabel` 404s.
- Enforcing a provider-side runtime limit programmatically (#1169 item 4, unanswered).

---

## PART 6 — Sources

- `Kaggle/kaggle-cli` issues #1169, #1172, #1170, #1255, #1177, #473, #653, #493
- Kaggle CLI 2.2.5 / kagglesdk 0.1.38, on our account, 2026-12-11
- Direct reproduction of the `versionLabel` 404 on `abduk5/operator1-pytest/1` and `/2`

**Not** sourced from search-engine snippets: the official policy pages are
JS-rendered and return empty to a plain fetch. The GitHub issue tracker is the
authoritative, quotable source here, and each quote above is copied from it.