#!/bin/sh
# Run as the same unprivileged user for every invocation.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
CONFIG=${LOXSKODA_CONFIG:-$ROOT/config.json}
PYTHON=${LOXSKODA_PYTHON:-$ROOT/venv/bin/python}
STATE_DIR=${LOXSKODA_STATE_DIR:-$ROOT/data}
PIDFILE=$STATE_DIR/loxskoda.pid
LOGFILE=$STATE_DIR/loxskoda.log
mkdir -p "$STATE_DIR"
umask 077
running() {
    [ -r "$PIDFILE" ] || return 1
    pid=$(cat "$PIDFILE")
    case "$pid" in ''|*[!0-9]*) return 1;; esac
    kill -0 "$pid" 2>/dev/null || return 1
    # Reject stale/reused PIDs before status or stop signals.
    [ -r "/proc/$pid/cmdline" ] || return 1
    tr '\000' ' ' < "/proc/$pid/cmdline" | grep -q 'loxskoda --config'
}
case "${1:-status}" in
    run)
        cd "$ROOT"
        exec "$PYTHON" -m loxskoda --config "$CONFIG"
        ;;
    start)
        # Capture validation and shell errors even before the daemon is launched.
        exec >> "$LOGFILE" 2>&1
        printf '\nStarting LoxSkoda: %s\n' "$(date)"
        if running; then printf 'Already running: %s\n' "$pid"; exit 0; fi
        # mkdir provides a portable lock across competing start invocations.
        lock=$STATE_DIR/start.lock
        if ! mkdir "$lock" 2>/dev/null; then echo 'Another start is in progress'; exit 1; fi
        trap 'rmdir "$lock"' EXIT HUP INT TERM
        cd "$ROOT"
        "$PYTHON" -m loxskoda --config "$CONFIG" --check-config
        nohup "$PYTHON" -m loxskoda --config "$CONFIG" >> "$LOGFILE" 2>&1 &
        echo "$!" > "$PIDFILE"
        sleep 2
        if ! running; then echo "Start failed; see $LOGFILE"; exit 1; fi
        echo "Started: $pid"
        ;;
    stop)
        if running; then
            kill "$pid"
            count=0
            while kill -0 "$pid" 2>/dev/null && [ "$count" -lt 40 ]; do
                sleep 1
                count=$((count + 1))
            done
            if kill -0 "$pid" 2>/dev/null; then echo 'Service did not stop gracefully'; exit 1; fi
        fi
        rm -f "$PIDFILE"
        echo 'Stopped'
        ;;
    restart)
        "$0" stop
        exec "$0" start
        ;;
    status)
        if running; then echo "Running: $pid"; else echo 'Stopped'; exit 3; fi
        ;;
    log)
        exec tail -n 100 "$LOGFILE"
        ;;
    *) echo "Usage: $0 {start|stop|restart|status|run|log}"; exit 2;;
esac
