#!/usr/bin/env bash
# Install from the checkout without root access or third-party Python packages.
set -eu
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
root="$(pwd -P)"
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,11) else "Python 3.11+ required")'
if [[ ! -x .venv/bin/python ]]; then python3 -m venv --without-pip .venv; fi
for tool in flock setsid xdg-open; do
    command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done
for tool in parec pactl; do
    command -v "$tool" >/dev/null || echo "Install $tool for audio monitoring." >&2
done
./scripts/launch.sh --check
apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$apps"
python3 - "$root" "$apps" <<'PY'
from pathlib import Path
import sys

root, apps = map(Path, sys.argv[1:])
for action, label in [('launch', 'Ring Synth Studio'), ('stop', 'Stop Ring Synth Studio')]:
    path = str(root / 'scripts' / (action + '.sh'))
    if any(c in path for c in '\n\r"\\$`'):
        raise SystemExit('Please use a simple checkout directory name.')
    entry = apps / ('io.github.cwwjacobs.RingSynth.' + action + '.desktop')
    entry.write_text(f"""[Desktop Entry]
Type=Application
Name={label}
Exec="{path.replace('%', '%%')}"
Icon=audio-x-generic
Terminal=false
Categories=AudioVideo;
""")
PY
echo "Installed Ring Synth Studio. Keep this checkout in place. Run ./scripts/launch.sh to start."
