#!/usr/bin/env bash
# Start (or stop/restart) the Operator 1 dashboard as a detached process.
#
# The dashboard is a read-only viewer of cache/run_state/ telemetry.  It can
# be stopped, restarted or upgraded at any time without touching a running
# pipeline: the pipeline is spawned in its own session and never becomes a
# child of the dashboard process.
#
# Usage:
#   scripts/start-dashboard.sh            # start in the background
#   scripts/start-dashboard.sh status
#   scripts/start-dashboard.sh stop
#   scripts/start-dashboard.sh restart
#   scripts/start-dashboard.sh foreground # run in this terminal
#
# Environment:
#   OP1_HOST, OP1_PORT        bind address (default 127.0.0.1:8080)
#   OP1_PYTHON                interpreter override
#   OP1_RUN_STATE_DIR         telemetry directory (default cache/run_state)

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

STATE_DIR="${OP1_RUN_STATE_DIR:-$ROOT/cache/run_state}"
PID_FILE="$STATE_DIR/dashboard.pid"
LOG_FILE="$STATE_DIR/dashboard.log"
mkdir -p "$STATE_DIR"

PYTHON="${OP1_PYTHON:-}"
if [[ -z "$PYTHON" ]]; then
    for candidate in "$ROOT/.venv/bin/python" "$ROOT/venv/bin/python"; do
        if [[ -x "$candidate" ]]; then
            PYTHON="$candidate"
            break
        fi
    done
fi
PYTHON="${PYTHON:-python3}"

dashboard_pid() {
    if [[ -f "$PID_FILE" ]]; then
        local pid
        pid="$(cat "$PID_FILE" 2>/dev/null || true)"
        if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
            printf '%s' "$pid"
        fi
    fi
}

start_background() {
    local pid
    pid="$(dashboard_pid)"
    if [[ -n "$pid" ]]; then
        echo "Dashboard already running (pid $pid)."
        return 0
    fi

    setsid nohup "$PYTHON" dashboard.py >>"$LOG_FILE" 2>&1 </dev/null &
    echo "Dashboard starting; log: $LOG_FILE"

    for _ in $(seq 1 50); do
        pid="$(dashboard_pid)"
        if [[ -n "$pid" ]]; then
            echo "Dashboard running (pid $pid) on http://${OP1_HOST:-127.0.0.1}:${OP1_PORT:-8080}"
            return 0
        fi
        sleep 0.2
    done

    echo "Dashboard did not write a pid within 10s; check $LOG_FILE" >&2
    return 1
}

stop_background() {
    local pid
    pid="$(dashboard_pid)"
    if [[ -z "$pid" ]]; then
        echo "Dashboard is not running."
        return 0
    fi

    kill "$pid" 2>/dev/null || true
    for _ in $(seq 1 50); do
        if ! kill -0 "$pid" 2>/dev/null; then
            rm -f "$PID_FILE"
            echo "Dashboard stopped."
            return 0
        fi
        sleep 0.2
    done

    kill -9 "$pid" 2>/dev/null || true
    rm -f "$PID_FILE"
    echo "Dashboard killed."
}

case "${1:-start}" in
    start)
        start_background
        ;;
    stop)
        stop_background
        ;;
    restart)
        stop_background
        start_background
        ;;
    status)
        pid="$(dashboard_pid)"
        if [[ -n "$pid" ]]; then
            echo "Dashboard running (pid $pid) on http://${OP1_HOST:-127.0.0.1}:${OP1_PORT:-8080}"
            exit 0
        fi
        echo "Dashboard is not running."
        exit 1
        ;;
    foreground)
        exec "$PYTHON" dashboard.py
        ;;
    *)
        echo "Usage: $0 {start|stop|restart|status|foreground}" >&2
        exit 2
        ;;
esac
