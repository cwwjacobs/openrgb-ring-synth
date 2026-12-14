#!/usr/bin/env bash
# One-click launcher: OpenRGB SDK server + audio-reactive engine + local Web UI.
#
# Safe to run repeatedly: anything already listening is reused.
# Logs: ~/.local/state/openrgb-ring-synth/{openrgb,engine}.log
set -u

REPO_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$REPO_DIR/.venv/bin/python"
OPENRGB="${OPENRGB_BIN:-$HOME/.local/bin/openrgb}"
STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/openrgb-ring-synth"
LOG_OPENRGB="$STATE_DIR/openrgb.log"
LOG_ENGINE="$STATE_DIR/engine.log"

SDK_HOST=127.0.0.1
SDK_PORT=6742
WEB_PORT=8765
URL="http://127.0.0.1:$WEB_PORT/"

mkdir -p "$STATE_DIR"

notify() {
    command -v notify-send >/dev/null 2>&1 && notify-send "OpenRGB Ring Synth" "$1" || true
}

fail() {
    notify "Could not start: $1
Logs: $STATE_DIR"
    exit 1
}

port_open() {
    (exec 3<>"/dev/tcp/$SDK_HOST/$1") 2>/dev/null
}

# wait_port <port> <seconds>
wait_port() {
    local waited=0
    local limit=$(( $2 * 4 ))
    while [ "$waited" -lt "$limit" ]; do
        port_open "$1" && return 0
        sleep 0.25
        waited=$((waited + 1))
    done
    return 1
}

[ -x "$PY" ] || fail "Python environment missing at $PY"
[ -x "$OPENRGB" ] || fail "OpenRGB launcher missing at $OPENRGB"
[ -d "$REPO_DIR" ] || fail "project folder missing at $REPO_DIR"

cd "$REPO_DIR" || fail "cannot enter $REPO_DIR"

# 1. OpenRGB SDK server (must run outside any sandbox to see hidraw devices).
if ! port_open "$SDK_PORT"; then
    setsid nohup "$OPENRGB" --server --server-host "$SDK_HOST" --server-port "$SDK_PORT" \
        >>"$LOG_OPENRGB" 2>&1 </dev/null &
    wait_port "$SDK_PORT" 20 || fail "OpenRGB SDK server did not open port $SDK_PORT"
fi

# 2. Engine + Web UI.
if ! port_open "$WEB_PORT"; then
    setsid nohup "$PY" -m openrgb_ring_synth --port "$WEB_PORT" --telemetry-hz 30 \
        >>"$LOG_ENGINE" 2>&1 </dev/null &
    wait_port "$WEB_PORT" 20 || fail "engine did not open port $WEB_PORT"
fi

# 3. Open the UI once the engine has had a moment to attach to the SDK.
sleep 1
xdg-open "$URL" >/dev/null 2>&1 </dev/null &
notify "Running at $URL — use Stop OpenRGB Ring Synth to shut it down."
