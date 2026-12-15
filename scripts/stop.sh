#!/usr/bin/env bash
# Only signal the engine for this profile. Leave other SDK clients and OpenRGB running.
set -eu
PROFILE="${XDG_DATA_HOME:-$HOME/.local/share}/openrgb-ring-synth/studio"
STATE="${XDG_STATE_HOME:-$HOME/.local/state}/openrgb-ring-synth/studio"
[[ -f "$STATE/engine.pid" ]] || exit 0
exec 9>"$STATE/launch.lock"
flock 9
read -r pid < "$STATE/engine.pid"
[[ $pid =~ ^[0-9]+$ ]] || exit 1
matches() {
    grep -Fzxq -- openrgb_ring_synth "/proc/$pid/cmdline" 2>/dev/null &&
    grep -Fzxq -- "$PROFILE/scenes" "/proc/$pid/cmdline" 2>/dev/null
}
if matches; then
    kill -TERM "$pid"
    for ((i=0;i<80;i++)); do matches || break; sleep .1; done
    if matches; then echo 'Engine is still stopping.' >&2; exit 1; fi
fi
rm -f "$STATE/engine.pid"
