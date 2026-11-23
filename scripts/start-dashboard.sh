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
#   OP1_START_TIMEOUT         seconds to wait for the server (default 30)

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

STATE_DIR="${OP1_RUN_STATE_DIR:-$ROOT/cache/run_state}"
PID_FILE="$STATE_DIR/dashboard.pid"
LOG_FILE="$STATE_DIR/dashboard.log"
HOST="${OP1_HOST:-127.0.0.1}"
PORT="${OP1_PORT:-8080}"
START_TIMEOUT="${OP1_START_TIMEOUT:-30}"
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

pid_alive() {
    [[ -n "${1:-}" ]] && kill -0 "$1" 2>/dev/null
}

dashboard_pid() {
    if [[ -f "$PID_FILE" ]]; then
        local pid
        pid="$(cat "$PID_FILE" 2>/dev/null || true)"
        if pid_alive "$pid"; then
            printf '%s' "$pid"
        fi
    fi
}

# Something (possibly a dashboard started before this script existed, or one
# whose pid file was lost) is listening on the port.  Treat that as "already
# running" instead of spawning a second server that would fail to bind.
port_in_use() {
    (exec 3<>"/dev/tcp/$HOST/$PORT") 2>/dev/null && exec 3>&- && return 0
    return 1
}

# Best-effort: find the pid listening on the port when the pid file is gone.
listener_pid() {
    command -v ss >/dev/null 2>&1 || return 0
    ss -ltnpH "sport = :$PORT" 2>/dev/null \
        | grep -o 'pid=[0-9]*' \
        | head -1 \
        | cut -d= -f2
}

tail_log() {
    if [[ -f "$LOG_FILE" ]]; then
        echo "Last lines of $LOG_FILE:" >&2
        tail -n 20 "$LOG_FILE" >&2 || true
    fi
}

start_background() {
    local pid
    pid="$(dashboard_pid)"
    if [[ -n "$pid" ]]; then
        echo "Dashboard already running (pid $pid) on http://$HOST:$PORT"
        return 0
    fi

    if port_in_use; then
        echo "Port $HOST:$PORT is already in use by another process." >&2
        echo "If it is an older dashboard, stop it first: $0 stop" >&2
        echo "Or start this one elsewhere: OP1_PORT=8081 $0" >&2
        return 1
    fi

    # A pid file whose process is gone is stale; remove it so success below
    # cannot be confused with a leftover from an earlier crash.
    rm -f "$PID_FILE"

    setsid nohup "$PYTHON" dashboard.py >>"$LOG_FILE" 2>&1 </dev/null &
    local spawned=$!
    echo "Dashboard starting (pid $spawned); log: $LOG_FILE"

    local waited=0
    while (( waited < START_TIMEOUT * 5 )); do
        if ! pid_alive "$spawned"; then
            echo "Dashboard exited during startup." >&2
            tail_log
            rm -f "$PID_FILE"
            return 1
        fi
        pid="$(dashboard_pid)"
        if [[ -n "$pid" ]]; then
            echo "Dashboard running (pid $pid) on http://$HOST:$PORT"
            return 0
        fi
        sleep 0.2
        waited=$(( waited + 1 ))
    done

    echo "Dashboard did not become ready within ${START_TIMEOUT}s (pid $spawned still alive)." >&2
    echo "It may still be starting; check: $0 status" >&2
    tail_log
    return 1
}

stop_background() {
    local pid
    pid="$(dashboard_pid)"
    if [[ -z "$pid" ]] && port_in_use; then
        # The pid file was lost but a dashboard is serving the port.
        pid="$(listener_pid)"
        if [[ -n "$pid" ]] && pid_alive "$pid"; then
            echo "Recovered dashboard pid $pid from port $PORT."
        else
            echo "Port $HOST:$PORT is in use but its pid is not visible." >&2
            echo "Run: ss -ltnp 'sport = :$PORT'" >&2
            return 1
        fi
    fi

    if [[ -z "$pid" ]]; then
        echo "Dashboard is not running."
        rm -f "$PID_FILE"
        return 0
    fi

    kill "$pid" 2>/dev/null || true
    local waited=0
    while (( waited < 50 )); do
        if ! pid_alive "$pid"; then
            rm -f "$PID_FILE"
            echo "Dashboard stopped."
            return 0
        fi
        sleep 0.2
        waited=$(( waited + 1 ))
    done

    kill -9 "$pid" 2>/dev/null || true
    rm -f "$PID_FILE"
    echo "Dashboard killed."
}

status_background() {
    local pid
    pid="$(dashboard_pid)"
    if [[ -n "$pid" ]]; then
        echo "Dashboard running (pid $pid) on http://$HOST:$PORT"
        return 0
    fi
    if port_in_use; then
        echo "Port $HOST:$PORT is in use, but $PID_FILE does not point at it."
        return 1
    fi
    echo "Dashboard is not running."
    return 1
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
        status_background
        ;;
    foreground)
        exec "$PYTHON" dashboard.py
        ;;
    *)
        echo "Usage: $0 {start|stop|restart|status|foreground}" >&2
        exit 2
        ;;
esac
