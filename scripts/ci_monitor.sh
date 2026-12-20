#!/usr/bin/env bash
# Monitor GitHub CI for this repo without the sloppiness of ad-hoc polling.
#
# Why this exists (the failure it replaces)
# -----------------------------------------
# Earlier in this engagement CI was "monitored" by starting a local full-suite run, polling it a
# few times, and then cancelling it at 37 minutes with **no result at all**. That is the worst of
# both worlds: the local run contradicted the user's standing rule ("the full suite runs on CI,
# never locally"), and it produced no evidence either way. This script does the CI-side job
# properly and is the single supported way to watch a run.
#
# What it does
# ------------
#   1. Resolves the run (explicit id, or the latest for the current branch/commit).
#   2. Waits for it with `gh run watch --exit-status` — a real blocking wait with a correct exit
#      code, not a sleep loop.
#   3. On ANY outcome, prints a machine-readable summary and, on failure, the failed steps plus
#      the tail of the failing job's log, so the diagnosis does not need a second manual pass.
#
# Measured design inputs (from `gh run list`, this repo):
#   * CI wall clock is 29-34 minutes for the Tests workflow, so any wait must tolerate ~40 min.
#   * The Tests workflow has ONE job with a fast pass and a slow pass, and uploads junit-fast.xml /
#     junit-slow.xml as the `junit` artifact even on failure.
#
# Donor (read at source): gh-dash, `internal/tui/components/prssection/watchChecks.go` (12.8k
# stars). Its lesson is exactly the one this script needed: DO NOT hand-roll polling -- delegate
# the wait to gh's own blocking watch. It uses the PR-scoped form, `gh pr checks --watch
# --fail-fast <n> -R <repo>`, in a background goroutine and then reads the SUCCESS/FAILURE
# rollup. This script uses the RUN-scoped form (`gh run watch`) because it must also work when no
# PR exists, and adds the donor's PR path for when one does.
#
# Usage:
#   scripts/ci_monitor.sh                 # latest run for the current branch
#   scripts/ci_monitor.sh <run-id>        # a specific run
#   scripts/ci_monitor.sh --list          # recent runs, no wait
#   scripts/ci_monitor.sh --diagnose      # diagnose the latest FAILED run
#   scripts/ci_monitor.sh --pr [<n>]      # watch a PR's checks (the donor's form)
#
# Exit codes: 0 success, 1 failure, 8 nothing to watch, 9 gh unavailable/unauth, 10 timeout.

set -uo pipefail

REPO_ARGS=()
if [[ -n "${CI_REPO:-}" ]]; then
    REPO_ARGS=(--repo "$CI_REPO")
fi

gh_ready() {
    command -v gh >/dev/null 2>&1 || return 1
    gh auth status >/dev/null 2>&1 || return 1
    return 0
}

branch() {
    git rev-parse --abbrev-ref HEAD 2>/dev/null || echo ""
}

list_runs() {
    gh run list "${REPO_ARGS[@]}" --limit 10 \
        --json databaseId,status,conclusion,workflowName,headBranch,headSha,createdAt,updatedAt \
        | python3 -c '
import json, sys
from datetime import datetime
rows = json.load(sys.stdin)
for r in rows:
    dur = ""
    if r.get("startedAt") or r.get("updatedAt"):
        try:
            a = datetime.fromisoformat(r["createdAt"].replace("Z", "+00:00"))
            b = datetime.fromisoformat(r["updatedAt"].replace("Z", "+00:00"))
            dur = f"{(b - a).total_seconds() / 60:5.1f}m"
        except Exception:
            pass
    print(f'"'"'{r["databaseId"]}  {r["status"]:11s} {str(r["conclusion"]):9s} {dur}  {r["workflowName"][:22]:24s} {r["headBranch"][:26]:28s} {r["headSha"][:8]}'"'"')
'
}

# Resolve the run id: explicit arg, else latest for the current branch.
resolve_run() {
    local want_branch
    want_branch="$(branch)"
    gh run list "${REPO_ARGS[@]}" --limit 20 \
        --json databaseId,headBranch,workflowName 2>/dev/null \
        | python3 -c '
import json, sys
want = sys.argv[1]
try:
    rows = json.load(sys.stdin)
except Exception:
    rows = []
# Prefer the newest run on this branch; fall back to the newest overall.
for r in rows:
    if r["headBranch"] == want:
        print(r["databaseId"]); raise SystemExit
if rows:
    print(rows[0]["databaseId"])
' "$want_branch"
}

latest_failed_run() {
    gh run list "${REPO_ARGS[@]}" --limit 40 --status failure \
        --json databaseId,workflowName | python3 -c '
import json, sys
rows = json.load(sys.stdin)
# Prefer the TestS workflow; fall back to the newest failure of any workflow.
for r in rows:
    if "Tests" in (r.get("workflowName") or ""):
        print(r["databaseId"]); raise SystemExit
if rows:
    print(rows[0]["databaseId"])
'
}

summarize() {
    local rid="$1"
    gh run view "$rid" "${REPO_ARGS[@]}" \
        --json status,conclusion,displayTitle,headBranch,headSha,jobs,url \
        | python3 -c '
import json, sys
d = json.load(sys.stdin)
print("RUN      ", d.get("headSha", "")[:8], d.get("headBranch"))
print("TITLE    ", (d.get("displayTitle") or "")[:80])
print("STATUS   ", d.get("status"), "/", d.get("conclusion"))
print("URL      ", d.get("url"))
for j in d.get("jobs", []):
    name = (j.get("name") or "")[:44]
    print("  JOB %-46s %-11s %s" % (name, j.get("status"), j.get("conclusion")))
'
}

diagnose() {
    local rid="$1"
    echo "--- failed steps ---"
    gh run view "$rid" "${REPO_ARGS[@]}" --log-failed 2>/dev/null \
        | grep -E 'FAILED|ERROR|assert|Error:' | head -40
    echo "--- (full failing log: gh run view $rid --log-failed) ---"
}

main() {
    gh_ready || { echo "gh not available or not authenticated" >&2; exit 9; }

    case "${1:-}" in
        --list)
            list_runs; exit 0 ;;
        --pr)
            # The donor's form: `gh pr checks --watch`, which blocks until the checks finish.
            # Requires an open PR for this branch (checked first, because gh's error for a
            # missing PR is less clear than saying so).
            pr_num="${2:-}"
            if [[ -z "$pr_num" ]]; then
                pr_num="$(gh pr list "${REPO_ARGS[@]}" --head "$(branch)" --state open \
                    --json number --jq '.[0].number' 2>/dev/null)"
            fi
            if [[ -z "$pr_num" || "$pr_num" == "null" ]]; then
                echo "no open PR for branch '$(branch)'; use the run-scoped form instead" >&2
                exit 8
            fi
            echo "watching checks for PR #$pr_num (blocks until they finish)"
            gh pr checks "$pr_num" "${REPO_ARGS[@]}" --watch --fail-fast
            rc=$?
            echo "RESULT: pr checks exit $rc"
            exit $rc ;;
        --diagnose)
            # The latest FAILED run, not the latest run: diagnosing a success prints nothing
            # useful, and an earlier version did exactly that (it resolved 49415046466, a success,
            # while the failure was 49328915786).
            rid="$(latest_failed_run)"
            [[ -n "$rid" ]] || { echo "no failed runs found" >&2; exit 8; }
            summarize "$rid"; diagnose "$rid"; exit 0 ;;
        -h|--help)
            sed -n '2,30p' "$0"; exit 0 ;;
    esac

    local rid="${1:-}"
    if [[ -z "$rid" ]]; then
        rid="$(resolve_run)"
        [[ -n "$rid" ]] || { echo "no runs found to watch" >&2; exit 8; }
    fi

    echo "watching run $rid (CI takes 29-34 min here; this blocks)"
    # A real wait with a correct exit code. --interval keeps the output quiet; the terminal shows
    # progress. The overall guard is generous: measured worst case is ~34 min.
    # Capture gh's status DIRECTLY. An earlier version read `$?` after `fi`, which is the exit
    # status of the `if` statement itself (always 0 with no `else`), so a failed run reported
    # "RESULT: failure (exit 0)" -- a contradictory message produced by a real bug.
    timeout 3000 gh run watch "$rid" "${REPO_ARGS[@]}" --exit-status --compact --interval 20
    rc=$?
    if [[ $rc -eq 0 ]]; then
        echo
        summarize "$rid"
        echo "RESULT: success"
        exit 0
    fi
    echo
    summarize "$rid" || true
    if [[ $rc -eq 124 ]]; then
        echo "RESULT: timeout after 50 min (the run may still be going: gh run view $rid)"
        exit 10
    fi
    echo "RESULT: failure (exit $rc)"
    diagnose "$rid"
    exit 1
}

main "$@"
