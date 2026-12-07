#!/usr/bin/env bash
# Verify the Lean formalisation of Operator 1's interval invariants.
#
# Exits non-zero if any proof fails to check. Lean is expected on PATH via elan;
# if it is not, the script says so and exits 0 so it cannot break a laptop that
# simply does not have Lean installed (which is the case by default).
set -euo pipefail

cd "$(dirname "$0")"

if ! command -v lean >/dev/null 2>&1; then
  echo "lean not found on PATH -- skipping formal verification."
  echo "Install with: curl https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh -sSf | sh"
  exit 0
fi

echo "lean: $(lean --version 2>/dev/null || echo 'version unavailable')"
echo "checking Interval.lean ..."

# Lean writes diagnostics to stdout and exits non-zero on any error.
if lean Interval.lean; then
  echo "OK: all theorems verified"
else
  echo "FAILED: a proof did not check" >&2
  exit 1
fi
