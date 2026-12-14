#!/usr/bin/env bash
# Stop everything the launcher starts: engine + Web UI, then the OpenRGB SDK server.
set -u

notify() {
    command -v notify-send >/dev/null 2>&1 && notify-send "OpenRGB Ring Synth" "$1" || true
}

# kill_matching <pgrep -f pattern>
# Only ever signals processes whose executable is Python or OpenRGB, so shells,
# editors or greps that merely mention the pattern are never touched.
kill_matching() {
    local pid comm
    for pid in $(pgrep -f -- "$1" 2>/dev/null); do
        [ "$pid" = "$$" ] && continue
        [ "$pid" = "$PPID" ] && continue
        comm="$(ps -o comm= -p "$pid" 2>/dev/null)"
        case "$comm" in
            python*|OpenRGB*) kill "$pid" 2>/dev/null || true ;;
        esac
    done
}

kill_matching "-m openrgb_ring_synth"
kill_matching "squashfs-root/usr/bin/OpenRGB --server"

# Give processes a moment to exit, then make sure stubborn leftovers are gone.
sleep 2
kill_matching "-m openrgb_ring_synth"
kill_matching "squashfs-root/usr/bin/OpenRGB --server"

still_up=""
for port in 8765 6742; do
    if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then
        still_up="$still_up $port"
    fi
done

if [ -n "$still_up" ]; then
    notify "Still listening on:$still_up — re-run Stop in a moment."
    exit 1
fi

notify "Stopped."
