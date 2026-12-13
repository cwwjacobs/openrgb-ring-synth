"""Atomic JSON preset persistence store, validation helpers, and starter preset management."""

from __future__ import annotations

from dataclasses import replace
import json
import os
from pathlib import Path
import re
import tempfile

from openrgb_ring_synth.compositor.base import require_bool
from openrgb_ring_synth.compositor.registry import LayerRegistry, create_default_registry
from openrgb_ring_synth.models import Preset, Topology
from openrgb_ring_synth.topology.geometry import resolve_zone_rings

_PRESET_ID_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")


def validate_preset_id(preset_id: str) -> str:
    """Validate that `preset_id` is a safe, filename-friendly slug (no path traversal or control chars)."""
    if not isinstance(preset_id, str):
        raise TypeError(f"preset_id must be a str, got {type(preset_id).__name__}")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in preset_id) or _PRESET_ID_RE.fullmatch(preset_id) is None:
        raise ValueError(
            f"Invalid preset_id {preset_id!r}; expected 1..64 ASCII letters/digits/hyphens/underscores "
            "starting with an alphanumeric character"
        )
    return preset_id


def _validate_preset_layers(preset: Preset, registry: LayerRegistry) -> None:
    for layer_spec in preset.layers:
        registry.validate_spec(layer_spec)


def save_preset_file(
    preset: Preset,
    path: str | Path,
    *,
    registry: LayerRegistry | None = None,
    validate_layers: bool = True,
) -> Path:
    """Atomically write `preset` as formatted JSON to `path` via temp file + fsync + replace."""
    if not isinstance(preset, Preset):
        raise TypeError(f"preset must be Preset, got {type(preset).__name__}")
    require_bool(validate_layers, "validate_layers")
    validate_preset_id(preset.id)

    if validate_layers:
        active_registry = registry if registry is not None else create_default_registry()
        _validate_preset_layers(preset, active_registry)

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(preset.to_dict(), indent=2, sort_keys=False) + "\n"

    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=str(target.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return target


def load_preset_file(
    path: str | Path,
    *,
    registry: LayerRegistry | None = None,
    validate_layers: bool = True,
) -> Preset:
    """Load and validate a `Preset` from a JSON file."""
    require_bool(validate_layers, "validate_layers")
    source = Path(path)
    raw_text = source.read_text(encoding="utf-8")
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid preset JSON in {source}: {exc}") from exc

    preset = Preset.from_dict(parsed)
    validate_preset_id(preset.id)
    if validate_layers:
        active_registry = registry if registry is not None else create_default_registry()
        _validate_preset_layers(preset, active_registry)
    return preset


def check_preset_topology(preset: Preset, topology: Topology) -> tuple[str, ...]:
    """Return warning messages for any preset layers whose `zone_id` is absent in `topology`."""
    if not isinstance(preset, Preset):
        raise TypeError(f"preset must be Preset, got {type(preset).__name__}")
    if not isinstance(topology, Topology):
        raise TypeError(f"topology must be Topology, got {type(topology).__name__}")

    warnings: list[str] = []
    for layer in preset.layers:
        try:
            rings = resolve_zone_rings(topology, layer.zone_id)
        except KeyError:
            warnings.append(
                f"Layer {layer.id!r} references zone_id {layer.zone_id!r}, "
                f"which is not mapped in topology {topology.name!r}"
            )
            continue
        if not rings:
            warnings.append(
                f"Layer {layer.id!r} resolved zero rings for zone_id {layer.zone_id!r} "
                f"in topology {topology.name!r}"
            )
    return tuple(warnings)


class PresetStore:
    """Directory-backed atomic JSON store for lighting presets."""

    def __init__(
        self,
        directory: str | Path,
        *,
        registry: LayerRegistry | None = None,
        validate_layers: bool = True,
    ) -> None:
        if registry is not None and not isinstance(registry, LayerRegistry):
            raise TypeError(f"registry must be LayerRegistry or None, got {type(registry).__name__}")
        require_bool(validate_layers, "validate_layers")
        self._directory = Path(directory)
        self._registry = registry if registry is not None else create_default_registry()
        self._validate_layers = validate_layers

    @property
    def directory(self) -> Path:
        return self._directory

    @property
    def registry(self) -> LayerRegistry:
        return self._registry

    def preset_path(self, preset_id: str) -> Path:
        """Resolve a validated `preset_id` to its JSON path strictly inside `self.directory`."""
        safe_id = validate_preset_id(preset_id)
        root = self._directory.resolve()
        candidate = (root / f"{safe_id}.json").resolve()
        if candidate.parent != root:
            raise ValueError(f"Preset path escape detected for id {preset_id!r}")
        return candidate

    def validate_preset(self, preset: Preset) -> None:
        """Validate `preset` ID format and all layer specs against the active registry."""
        if not isinstance(preset, Preset):
            raise TypeError(f"preset must be Preset, got {type(preset).__name__}")
        validate_preset_id(preset.id)
        if self._validate_layers:
            _validate_preset_layers(preset, self._registry)

    def exists(self, preset_id: str) -> bool:
        return self.preset_path(preset_id).is_file()

    def save(self, preset: Preset) -> Path:
        """Validate and atomically persist `preset` into `<directory>/<preset.id>.json`."""
        self.validate_preset(preset)
        target = self.preset_path(preset.id)
        return save_preset_file(
            preset,
            target,
            registry=self._registry,
            validate_layers=self._validate_layers,
        )

    def load(self, preset_id: str) -> Preset:
        """Load and validate preset `<preset_id>.json`, verifying filename-to-ID integrity."""
        safe_id = validate_preset_id(preset_id)
        target = self.preset_path(safe_id)
        preset = load_preset_file(
            target,
            registry=self._registry,
            validate_layers=self._validate_layers,
        )
        if preset.id != safe_id:
            raise ValueError(
                f"Preset file {target.name!r} declares mismatched id {preset.id!r} (expected {safe_id!r})"
            )
        return preset

    def list_ids(self) -> tuple[str, ...]:
        """Return sorted valid preset IDs stored in `self.directory`."""
        if not self._directory.is_dir():
            return ()
        ids: list[str] = []
        for entry in self._directory.iterdir():
            if not entry.is_file() or entry.suffix != ".json" or entry.name.startswith("."):
                continue
            stem = entry.stem
            if _PRESET_ID_RE.fullmatch(stem) is not None:
                ids.append(stem)
        return tuple(sorted(ids))

    def list_presets(self) -> tuple[Preset, ...]:
        """Load and return all presets in `self.directory` sorted by preset ID."""
        return tuple(self.load(preset_id) for preset_id in self.list_ids())

    def delete(self, preset_id: str, *, missing_ok: bool = False) -> bool:
        """Delete a stored preset JSON file; returns True if deleted, False if absent & missing_ok."""
        require_bool(missing_ok, "missing_ok")
        target = self.preset_path(preset_id)
        if not target.exists():
            if missing_ok:
                return False
            raise FileNotFoundError(f"Preset {preset_id!r} not found at {target}")
        target.unlink()
        return True

    def duplicate(
        self,
        source_id: str,
        new_id: str,
        *,
        new_name: str | None = None,
        overwrite: bool = False,
    ) -> Preset:
        """Clone an existing preset under `new_id` and save it atomically."""
        require_bool(overwrite, "overwrite")
        validate_preset_id(source_id)
        safe_new_id = validate_preset_id(new_id)
        if not overwrite and self.exists(safe_new_id):
            raise FileExistsError(f"Preset {safe_new_id!r} already exists in {self._directory}")

        source = self.load(source_id)
        cloned_name = f"{source.name} (Copy)" if new_name is None else new_name
        cloned = replace(source, id=safe_new_id, name=cloned_name)
        self.save(cloned)
        return cloned
