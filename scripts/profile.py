"""Seed a private, portable user profile without overwriting edits or resurrecting deletions."""
import json
from pathlib import Path
import shutil
import sys

from openrgb_ring_synth.topology.store import create_default_halo2_topology, save_topology


def seed(root: Path, profile: Path) -> None:
    library = profile / "scenes"
    library.mkdir(parents=True, exist_ok=True)
    manifest = profile / "installed.json"
    known = set(json.loads(manifest.read_text())) if manifest.is_file() else set()
    for source in sorted((root / "presets").glob("*.json")):
        target = library / source.name
        if source.name not in known and not target.exists():
            shutil.copyfile(source, target)
        known.add(source.name)
    tmp = manifest.with_suffix(".tmp")
    tmp.write_text(json.dumps(sorted(known)) + "\n")
    tmp.replace(manifest)
    if not (profile / "topology.json").exists():
        layout = create_default_halo2_topology(
            controller_name="Unconfigured", zone_index=0,
            description="Preview only. Select a controller and header in Setup."
        )
        save_topology(layout, profile / "topology.json")
    if not (profile / "session.json").exists():
        (profile / "session.json").write_text('{"active_preset_id":"hub-prism"}\n')


if __name__ == "__main__":
    seed(Path(__file__).resolve().parents[1], Path(sys.argv[1]))
