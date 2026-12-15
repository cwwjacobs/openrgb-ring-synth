#!/usr/bin/env bash
# Start the local engine and open Studio. OpenRGB runs as a separate application.
set -eu
umask 077
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$ROOT"
PY="$ROOT/.venv/bin/python"
PROFILE="${XDG_DATA_HOME:-$HOME/.local/share}/openrgb-ring-synth/studio"
STATE="${XDG_STATE_HOME:-$HOME/.local/state}/openrgb-ring-synth/studio"
SYS="${SYSTEM_PYTHON:-/usr/bin/python3}"
export PYTHONPATH="$ROOT/src"
fail() {
    printf '%s\n' "$1" >&2
    if command -v notify-send >/dev/null; then notify-send 'Ring Synth' "$1" || true; fi
    exit 1
}
[[ -x $PY ]] || fail "Run ./scripts/install.sh first."
mkdir -p "$STATE"
exec 9>"$STATE/launch.lock"
flock 9
"$PY" scripts/profile.py "$PROFILE"
opts=(--presets-dir "$PROFILE/scenes" --topology "$PROFILE/topology.json" --session "$PROFILE/session.json")
case "${1-}" in
    --check) "$PY" -c 'from openrgb_ring_synth.cli import create_runtime,parse_args
e,s=create_runtime(parse_args())
print(e.preset.name, len(e.list_presets()), "scenes", e.topology.controller_name)' "${opts[@]}" --no-sdk --no-audio
        exit ;;
    --preview) opts+=(--no-sdk) ;;
    "") ;;
    *) fail "Usage: scripts/launch.sh [--preview|--check]" ;;
esac
running() {
    local pid
    read -r pid < "$STATE/engine.pid" || return 1
    [[ $pid =~ ^[0-9]+$ ]] && grep -Fzxq -- "$PROFILE/scenes" "/proc/$pid/cmdline" 2>/dev/null
}
port_open() { (exec 3<>/dev/tcp/127.0.0.1/8765) 2>/dev/null; }
if port_open; then
    running 2>/dev/null || fail "Port 8765 is already in use by another application or profile."
    if [[ ${1-} == --preview ]] && ! grep -Fzxq -- --no-sdk "/proc/$(cat "$STATE/engine.pid")/cmdline"; then
        fail "Stop the live engine first with scripts/stop.sh."
    fi
else
    setsid nohup "$PY" -m openrgb_ring_synth "${opts[@]}" >>"$STATE/engine.log" 2>&1 </dev/null 9>&- &
    echo "$!" > "$STATE/engine.pid"
    for ((i=0;i<80;i++)); do
        if port_open; then break; fi
        sleep .125
    done
    port_open && running || fail "Startup failed. See $STATE/engine.log."
fi
exec 9>&-
if [[ -x $SYS ]] && "$SYS" -m openrgb_ring_synth.studio --check >/dev/null 2>&1; then
    "$SYS" -m openrgb_ring_synth.studio >>"$STATE/desktop.log" 2>&1 && exit 0
fi
exec xdg-open http://127.0.0.1:8765/
