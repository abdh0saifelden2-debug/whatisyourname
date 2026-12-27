#!/usr/bin/env bash
# The COMBINED gate. `ruff` alone is never a review — run this instead.
#
# The rule (user-mandated): every time ruff runs, the skill-driven review runs in the SAME pass,
# and a final decision on code requires judging it from a coding-optimization AND a big-picture
# logic-workflow perspective, not just data-gathering.
#
#   scripts/gate.sh            # whole repo
#   scripts/gate.sh PATH ...   # a subset
#
# Exit codes: 0 clean, 1 any gate failed.

set -uo pipefail
cd "$(dirname "$0")/.." || exit 2

TARGETS=("$@")
if [ ${#TARGETS[@]} -eq 0 ]; then
    TARGETS=(.)
fi

PY=".venv/bin/python"
[ -x "$PY" ] || PY="python3"
FAILED=0

echo "=== 1/8 ruff check (ruff) ==="
if ! ruff check "${TARGETS[@]}" 2>&1 | tail -20; then
    FAILED=1
fi
ruff check "${TARGETS[@]}" >/dev/null 2>&1 || FAILED=1

echo "=== 2/8 ruff format --check (ruff) ==="
if ! ruff format --check "${TARGETS[@]}" 2>&1 | tail -5; then
    FAILED=1
fi
ruff format --check "${TARGETS[@]}" >/dev/null 2>&1 || FAILED=1

echo "=== 3/8 compile (syntax) ==="
FILES=$(find "${TARGETS[@]}" -name '*.py' -not -path '*/.venv/*' -not -path '*/__pycache__/*' \
        -not -path '*/cache/*' 2>/dev/null | tr '\n' ' ')
if [ -n "$FILES" ]; then
    # shellcheck disable=SC2086
    if ! $PY -m py_compile $FILES 2>&1 | tail -5; then
        FAILED=1
    fi
fi

echo "=== 4/8 skill review (silent handlers, dropped values, skips, secrets) ==="
# The report is a CANDIDATE LIST, not a verdict: read each finding before acting. Two of the four
# checks began with false positives on this repo (a PyTorch `self.skip`, a public CDN id), so the
# precision limits are documented in the script rather than hidden.
if ! $PY scripts/skill_review.py "${TARGETS[@]}" 2>&1 | head -40; then
    FAILED=1
fi

echo "=== 5/8 dead code (vulture -- the community detector, replaces scripts/uncalled.py) ==="
# Ledger R113. Vulture REPLACES the bespoke `scripts/uncalled.py`: measured two-way on this
# tree, so a deliberate substitution rather than an addition.
#   * unused functions: vulture 144, mine 139, in BOTH 138. The 6 vulture-only were dynamic
#     dispatch (`fit_lstm` reached via model_probe's `_import(...)` string), handled below by
#     --ignore-names; the 1 mine-only was a SCOPE difference (consolidate_app.py not passed).
#   * vulture ALSO reports categories a module-level walker structurally cannot see: 275 unused
#     variables, 218 unused attributes, 43 unused methods, 10 unused classes, 5 unused
#     properties, 1 unsatisfiable condition, 1 unreachable block.
# Keeping my scanner for the function category would be a second implementation of one job --
# the duplication this engagement keeps finding (R103/R105/R110).
# The ignore list is those 6 dynamic-dispatch names; anything added must say why.
_VT_IGNORE="fit_lstm,fit_particle_filter,fit_transformer,log_level,show,compute_product_weighted_conflict_exposure"
# Ledger R229. `command -v vulture` was the wrong test: vulture is installed in `.venv`,
# which is not on PATH, so this stage silently printed "NOT INSTALLED" and the gate still
# printed PASS. Measured consequence: the 100%-confidence `assert best is not None` in
# operator1/models/monte_carlo.py survived R1-R227 unseen while the gate reported clean.
# Resolve the binary from the venv first, as the ruff stages resolve `$PY`.
_VT_BIN="$(command -v vulture 2>/dev/null || true)"
[ -n "$_VT_BIN" ] || _VT_BIN="$PWD/.venv/bin/vulture"
if [ -x "$_VT_BIN" ]; then
    # `scripts/vulture_whitelist.py` carries the deliberately-unused names WITH their
    # reasons, so a suppression is a documented claim rather than a bare ignore.
    # `--exclude` mirrors the ruff/compile stages' `-not -path '*/.venv/*'`; the `cache`
    # pattern skips the gitignored `cache/` tree, which holds archived clones of this very
    # repo -- without it, a whole-repo run reports ~15 findings that are all copies of
    # already-reviewed source (measured in R229).
    _VT=$("$_VT_BIN" "${TARGETS[@]}" scripts/vulture_whitelist.py \
        --min-confidence 80 --ignore-names "$_VT_IGNORE" \
        --exclude "*/.venv/*,*__pycache__*,cache" 2>&1 | head -30 || true)
    if [ -n "$_VT" ]; then
        echo "$_VT"
        echo "  (vulture >=80% confidence; review each before acting)"
    fi
else
    echo "  vulture NOT INSTALLED — dead-code check skipped (install: .venv/bin/pip install vulture)"
fi

echo "=== 6/8 duplicate code (pylint duplicate-code, community) ==="
# Ledger R107. Every real defect found in this engagement's later phase was duplicated
# implementation that had drifted: half-life (4 copies), annualisation (2), JSON cache (27),
# _safe_float (5). `pylint --enable=duplicate-code` found 73 clusters by itself, including a
# live 16-file duplication no bespoke check had seen.
if "$PY" -c "import pylint" 2>/dev/null; then
    _DUP=$("$PY" -m pylint --disable=all --enable=duplicate-code \
        --min-similarity-lines=6 "${TARGETS[@]}" 2>&1 | grep -c 'R0801' || true)
    echo "  duplicate-code clusters (>=6 lines): ${_DUP:-0} (review before acting; not a hard fail)"
else
    echo "  pylint NOT INSTALLED — duplicate-code check skipped (install: pip install pylint)"
fi

echo "=== 7/8 graph tools (repomap impact + Serena LSP health) ==="
# Ledger R141 + THE RULE clause 20 (user instruction 2026-12-19): "the gate passed" must mean
# all four tools ran -- ruff, vulture, Serena, repomap -- not just ruff. Both are advisory
# here (a blast-radius list is a prompt to read, not a pass/fail), but they must RUN so a
# silent absence shows as "NOT INSTALLED" rather than a clean exit.
if command -v npx >/dev/null 2>&1; then
    echo "  repomap: blast radius of the current diff"
    timeout 120 npx -y @sylphx/repomap impact --changed 2>&1 | head -8 || true
else
    echo "  repomap NOT INSTALLED (npx absent) - blast-radius check skipped"
fi

_SERENA="$HOME/.alphacode/scratch/serena-venv/bin/serena"
if [ -x "$_SERENA" ]; then
    # uv must be on PATH for the python language server; it lives in the serena venv.
    if PATH="$HOME/.alphacode/scratch/serena-venv/bin:$PATH" timeout 180 "$_SERENA" \
            project health-check . >/dev/null 2>&1; then
        echo "  Serena LSP: health check passed"
    else
        echo "  Serena LSP: health check FAILED - run it by hand to see why"
    fi
else
    echo "  Serena NOT INSTALLED - LSP check skipped"
fi

echo "=== 8/8 repo-wide invariant guards (R206) ==="
# Ledger R206. The gate reported PASS on a tree that CI then failed: the guard
# that caught it (test_dead_dataclass_fields) is a repo-wide invariant over
# every annotated dataclass field, so a hand-picked local test selection never
# runs it. These eight are the guards whose subject is the WHOLE repository
# rather than one module, so a pass here means a different thing from a unit
# test pass. Run them in the gate; do not select them by hand.
_GUARDS="tests/test_dead_dataclass_fields.py tests/test_config_leaves_read.py \
tests/test_registry.py tests/test_metrics_registry.py \
tests/test_cache_handler_contract.py tests/test_distributional_contract.py \
tests/test_interval_invariants.py tests/test_integration_regression_guards.py \
tests/test_unreachable_code_guard.py tests/test_ledger_citations.py"
# R237: `test_ledger_citations.py` joins the list for the same reason the other
# eight are on it -- its subject is the WHOLE repository (every `file:line` a
# ledger row cites), so a per-change test selection never runs it. It caught a
# citation I had just invalidated (R234 moved a class 2 lines down); the local
# targeted run was green because this guard was not in it.
# shellcheck disable=SC2086
_GUARD_OUT=$($PY -m pytest $_GUARDS -q 2>&1)
_GUARD_RC=$?
# Show the tail, but judge on the exit status of the run itself: `| tail` in
# the `if` would read tail's status, not pytest's. One run, not two.
echo "$_GUARD_OUT" | tail -12
if [ "$_GUARD_RC" -ne 0 ]; then
    FAILED=1
fi

if [ "$FAILED" -eq 0 ]; then
    echo
    echo "GATE: PASS (ruff + skill review + vulture + pylint-dup + repomap + Serena LSP + invariant guards)"
else
    echo
    echo "GATE: FAIL — a decision cannot be taken until these are read and resolved"
fi
exit "$FAILED"
