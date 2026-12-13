"""Shared strongly typed data contracts for openrgb-ring-synth.

All KSL subsystems (topology, SDK transport, PipeWire audio/DSP, modular layer
compositor, and localhost Web UI) exchange instances of these validated,
JSON-serializable dataclasses.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
import math
import re
import struct
from typing import Any

SCHEMA_VERSION = 1
_HEX_COLOR_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


class BlendMode(str, Enum):
    """Zero-bleed compositing modes authorized by the Ultra Kernel."""

    REPLACE = "replace"
    FADE_BLACK = "fade_black"


def _require_non_empty_str(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _require_str(value: Any, field_name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string, got {type(value).__name__}")
    return value


def _require_bool(value: Any, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise TypeError(f"{field_name} must be a bool, got {type(value).__name__}")
    return value


def _require_int(
    value: Any,
    field_name: str,
    *,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{field_name} must be an int, got {type(value).__name__}")
    if min_value is not None and value < min_value:
        raise ValueError(f"{field_name} must be >= {min_value}, got {value}")
    if max_value is not None and value > max_value:
        raise ValueError(f"{field_name} must be <= {max_value}, got {value}")
    return value


def _require_float(
    value: Any,
    field_name: str,
    *,
    min_value: float | None = None,
    max_value: float | None = None,
    exclusive_min: float | None = None,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{field_name} must be a number, got {type(value).__name__}")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{field_name} must be finite, got {value!r}")
    if exclusive_min is not None and result <= exclusive_min:
        raise ValueError(f"{field_name} must be > {exclusive_min}, got {result}")
    if min_value is not None and result < min_value:
        raise ValueError(f"{field_name} must be >= {min_value}, got {result}")
    if max_value is not None and result > max_value:
        raise ValueError(f"{field_name} must be <= {max_value}, got {result}")
    return result


def _validate_json_value(value: Any, path: str) -> Any:
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{path} must contain only finite numbers")
        return value
    if isinstance(value, (list, tuple)):
        return [_validate_json_value(item, f"{path}[{idx}]") for idx, item in enumerate(value)]
    if isinstance(value, Mapping):
        out: dict[str, Any] = {}
        for k, v in value.items():
            if not isinstance(k, str):
                raise TypeError(f"{path} keys must be strings, got {type(k).__name__}")
            out[k] = _validate_json_value(v, f"{path}.{k}")
        return out
    raise TypeError(f"{path} contains non-JSON-serializable type {type(value).__name__}")


@dataclass(frozen=True)
class RgbColor:
    """Discrete locked 24-bit RGB color (8 bits per channel)."""

    r: int
    g: int
    b: int

    def __post_init__(self) -> None:
        _require_int(self.r, "r", min_value=0, max_value=255)
        _require_int(self.g, "g", min_value=0, max_value=255)
        _require_int(self.b, "b", min_value=0, max_value=255)

    @classmethod
    def from_hex(cls, value: str) -> RgbColor:
        """Parse a `#RRGGBB` or `RRGGBB` hex color string."""
        if not isinstance(value, str):
            raise TypeError(f"hex color must be a string, got {type(value).__name__}")
        match = _HEX_COLOR_RE.match(value.strip())
        if match is None:
            raise ValueError(f"Invalid hex color {value!r}; expected '#RRGGBB'")
        raw = match.group(1)
        return cls(int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))

    @classmethod
    def clamped(cls, r: float | int, g: float | int, b: float | int) -> RgbColor:
        """Create an `RgbColor` by clamping finite channel values into `[0, 255]`."""
        rf = _require_float(r, "r")
        gf = _require_float(g, "g")
        bf = _require_float(b, "b")
        return cls(
            max(0, min(255, int(round(rf)))),
            max(0, min(255, int(round(gf)))),
            max(0, min(255, int(round(bf)))),
        )

    @classmethod
    def parse(cls, value: RgbColor | str | Mapping[str, Any] | Sequence[int]) -> RgbColor:
        """Accept an `RgbColor`, `#RRGGBB` string, RGB dict, or 3-element RGB sequence."""
        if isinstance(value, cls):
            return value
        if isinstance(value, str):
            return cls.from_hex(value)
        if isinstance(value, Mapping):
            return cls.from_dict(value)
        if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
            if len(value) != 3:
                raise ValueError(f"RGB sequence must have 3 elements, got {len(value)}")
            return cls(
                _require_int(value[0], "r", min_value=0, max_value=255),
                _require_int(value[1], "g", min_value=0, max_value=255),
                _require_int(value[2], "b", min_value=0, max_value=255),
            )
        raise TypeError(f"Cannot parse RgbColor from {type(value).__name__}")

    def to_hex(self) -> str:
        """Format as canonical uppercase `#RRGGBB`."""
        return f"#{self.r:02X}{self.g:02X}{self.b:02X}"

    def as_tuple(self) -> tuple[int, int, int]:
        return (self.r, self.g, self.b)

    def is_black(self) -> bool:
        return self.r == 0 and self.g == 0 and self.b == 0

    def scaled(self, factor: float) -> RgbColor:
        """Scale intensity by `factor` clamped to `[0.0, 1.0]` without hue mixing."""
        amount = _require_float(factor, "factor")
        amount = max(0.0, min(1.0, amount))
        if amount == 0.0:
            return BLACK
        return RgbColor.clamped(self.r * amount, self.g * amount, self.b * amount)

    def with_gamma(self, gamma: float) -> RgbColor:
        """Apply perceptual gamma encoding (`(c / 255) ** gamma`)."""
        g = _require_float(gamma, "gamma", exclusive_min=0.0)
        if g == 1.0 or self.is_black():
            return self
        return RgbColor.clamped(
            ((self.r / 255.0) ** g) * 255.0,
            ((self.g / 255.0) ** g) * 255.0,
            ((self.b / 255.0) ** g) * 255.0,
        )

    def to_openrgb_bytes(self) -> bytes:
        """Encode to OpenRGB 4-byte wire format (`R, G, B, 0x00`)."""
        return struct.pack("<BBBB", self.r, self.g, self.b, 0)

    @classmethod
    def from_openrgb_bytes(cls, raw: bytes) -> RgbColor:
        """Decode OpenRGB 4-byte wire format (`R, G, B, reserved`)."""
        if len(raw) != 4:
            raise ValueError(f"OpenRGB color requires 4 bytes, got {len(raw)}")
        return cls(raw[0], raw[1], raw[2])

    def to_dict(self) -> dict[str, Any]:
        return {"r": self.r, "g": self.g, "b": self.b, "hex": self.to_hex()}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | str) -> RgbColor:
        if isinstance(data, str):
            return cls.from_hex(data)
        if not isinstance(data, Mapping):
            raise TypeError(f"RgbColor.from_dict expects mapping or hex string, got {type(data).__name__}")
        if "r" in data and "g" in data and "b" in data:
            color = cls(
                _require_int(data["r"], "r", min_value=0, max_value=255),
                _require_int(data["g"], "g", min_value=0, max_value=255),
                _require_int(data["b"], "b", min_value=0, max_value=255),
            )
            if "hex" in data and cls.from_hex(data["hex"]) != color:
                raise ValueError(f"RgbColor dict hex {data['hex']!r} mismatches rgb {color.as_tuple()}")
            return color
        if "hex" in data:
            return cls.from_hex(data["hex"])
        raise ValueError("RgbColor dict must contain ('r', 'g', 'b') or 'hex'")


BLACK = RgbColor(0, 0, 0)
WHITE = RgbColor(255, 255, 255)


@dataclass(frozen=True)
class RingZone:
    """Ordered mapping of physical LED indices representing a fan ring or strip zone."""

    id: str
    name: str
    led_indices: tuple[int, ...]
    is_ring: bool = True
    reverse: bool = False
    start_offset: int = 0
    group: str = "default"

    def __post_init__(self) -> None:
        _require_non_empty_str(self.id, "RingZone.id")
        _require_non_empty_str(self.name, "RingZone.name")
        _require_bool(self.is_ring, "RingZone.is_ring")
        _require_bool(self.reverse, "RingZone.reverse")
        _require_int(self.start_offset, "RingZone.start_offset")
        _require_non_empty_str(self.group, "RingZone.group")

        if isinstance(self.led_indices, (str, bytes, bytearray)) or not isinstance(
            self.led_indices, Sequence
        ):
            raise TypeError("RingZone.led_indices must be a sequence of non-negative ints")
        coerced = tuple(_require_int(idx, "RingZone.led_indices[]", min_value=0) for idx in self.led_indices)
        if not coerced:
            raise ValueError("RingZone.led_indices must not be empty")
        if len(set(coerced)) != len(coerced):
            raise ValueError(f"RingZone {self.id!r} contains duplicate LED indices")
        object.__setattr__(self, "led_indices", coerced)

    def __len__(self) -> int:
        return len(self.led_indices)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "led_indices": list(self.led_indices),
            "is_ring": self.is_ring,
            "reverse": self.reverse,
            "start_offset": self.start_offset,
            "group": self.group,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> RingZone:
        if not isinstance(data, Mapping):
            raise TypeError(f"RingZone.from_dict expects mapping, got {type(data).__name__}")
        return cls(
            id=data["id"],
            name=data.get("name", data["id"]),
            led_indices=tuple(data["led_indices"]),
            is_ring=data.get("is_ring", True),
            reverse=data.get("reverse", False),
            start_offset=data.get("start_offset", 0),
            group=data.get("group", "default"),
        )


@dataclass(frozen=True)
class Topology:
    """Physical OpenRGB controller/zone layout and its mapped logical rings."""

    controller_name: str
    zone_index: int
    total_leds: int
    rings: tuple[RingZone, ...] = ()
    name: str = "Default Topology"
    description: str = ""
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        _require_non_empty_str(self.controller_name, "Topology.controller_name")
        _require_int(self.zone_index, "Topology.zone_index", min_value=0)
        _require_int(self.total_leds, "Topology.total_leds", min_value=1)
        _require_non_empty_str(self.name, "Topology.name")
        _require_str(self.description, "Topology.description")
        _require_int(self.schema_version, "Topology.schema_version", min_value=1)

        if isinstance(self.rings, (str, bytes, bytearray)) or not isinstance(self.rings, Sequence):
            raise TypeError("Topology.rings must be a sequence of RingZone")
        coerced_rings = tuple(self.rings)
        seen_ids: set[str] = set()
        for ring in coerced_rings:
            if not isinstance(ring, RingZone):
                raise TypeError(f"Topology.rings items must be RingZone, got {type(ring).__name__}")
            if ring.id == "all" or ring.id.startswith("group:"):
                raise ValueError(f"RingZone.id {ring.id!r} is reserved for virtual zone resolution")
            if ring.id in seen_ids:
                raise ValueError(f"Duplicate RingZone.id {ring.id!r} in Topology")
            seen_ids.add(ring.id)
            out_of_range = [idx for idx in ring.led_indices if idx >= self.total_leds]
            if out_of_range:
                raise ValueError(
                    f"RingZone {ring.id!r} references LED index >= total_leds ({self.total_leds}): {out_of_range}"
                )
        object.__setattr__(self, "rings", coerced_rings)

    def ring_ids(self) -> tuple[str, ...]:
        return tuple(ring.id for ring in self.rings)

    def get_ring(self, ring_id: str) -> RingZone:
        for ring in self.rings:
            if ring.id == ring_id:
                return ring
        raise KeyError(f"RingZone {ring_id!r} not found in topology {self.name!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "name": self.name,
            "description": self.description,
            "controller_name": self.controller_name,
            "zone_index": self.zone_index,
            "total_leds": self.total_leds,
            "rings": [ring.to_dict() for ring in self.rings],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Topology:
        if not isinstance(data, Mapping):
            raise TypeError(f"Topology.from_dict expects mapping, got {type(data).__name__}")
        raw_rings = data.get("rings", ())
        if not isinstance(raw_rings, Sequence) or isinstance(raw_rings, (str, bytes)):
            raise TypeError("Topology.rings must be a list of ring mappings")
        return cls(
            controller_name=data["controller_name"],
            zone_index=data["zone_index"],
            total_leds=data["total_leds"],
            rings=tuple(RingZone.from_dict(item) for item in raw_rings),
            name=data.get("name", "Default Topology"),
            description=data.get("description", ""),
            schema_version=data.get("schema_version", SCHEMA_VERSION),
        )


@dataclass(frozen=True)
class BandConfig:
    """Frequency band and transient onset detector configuration."""

    id: str
    name: str
    low_hz: float
    high_hz: float
    gain: float = 1.0
    onset_threshold: float = 1.35
    cooldown_ms: float = 80.0
    smoothing: float = 0.25

    def __post_init__(self) -> None:
        _require_non_empty_str(self.id, "BandConfig.id")
        _require_non_empty_str(self.name, "BandConfig.name")
        low = _require_float(self.low_hz, "BandConfig.low_hz", exclusive_min=0.0, max_value=24000.0)
        high = _require_float(self.high_hz, "BandConfig.high_hz", exclusive_min=low, max_value=24000.0)
        gain = _require_float(self.gain, "BandConfig.gain", min_value=0.0)
        threshold = _require_float(self.onset_threshold, "BandConfig.onset_threshold", exclusive_min=0.0)
        cooldown = _require_float(self.cooldown_ms, "BandConfig.cooldown_ms", min_value=0.0)
        smoothing = _require_float(self.smoothing, "BandConfig.smoothing", min_value=0.0, max_value=1.0)
        object.__setattr__(self, "low_hz", low)
        object.__setattr__(self, "high_hz", high)
        object.__setattr__(self, "gain", gain)
        object.__setattr__(self, "onset_threshold", threshold)
        object.__setattr__(self, "cooldown_ms", cooldown)
        object.__setattr__(self, "smoothing", smoothing)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "low_hz": self.low_hz,
            "high_hz": self.high_hz,
            "gain": self.gain,
            "onset_threshold": self.onset_threshold,
            "cooldown_ms": self.cooldown_ms,
            "smoothing": self.smoothing,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> BandConfig:
        if not isinstance(data, Mapping):
            raise TypeError(f"BandConfig.from_dict expects mapping, got {type(data).__name__}")
        return cls(
            id=data["id"],
            name=data.get("name", data["id"]),
            low_hz=data["low_hz"],
            high_hz=data["high_hz"],
            gain=data.get("gain", 1.0),
            onset_threshold=data.get("onset_threshold", 1.35),
            cooldown_ms=data.get("cooldown_ms", 80.0),
            smoothing=data.get("smoothing", 0.25),
        )


def default_band_configs() -> tuple[BandConfig, ...]:
    """Return the standard 4-band full-spectrum DSP defaults per Standards.md."""
    return (
        BandConfig(
            id="sub_bass",
            name="Sub-Bass",
            low_hz=20.0,
            high_hz=75.0,
            gain=1.0,
            onset_threshold=1.35,
            cooldown_ms=90.0,
            smoothing=0.20,
        ),
        BandConfig(
            id="kick",
            name="Kick / Punch",
            low_hz=75.0,
            high_hz=180.0,
            gain=1.0,
            onset_threshold=1.35,
            cooldown_ms=80.0,
            smoothing=0.22,
        ),
        BandConfig(
            id="mids",
            name="Mids",
            low_hz=250.0,
            high_hz=2500.0,
            gain=1.0,
            onset_threshold=1.40,
            cooldown_ms=70.0,
            smoothing=0.28,
        ),
        BandConfig(
            id="highs",
            name="Highs / Hats",
            low_hz=5000.0,
            high_hz=16000.0,
            gain=1.0,
            onset_threshold=1.45,
            cooldown_ms=55.0,
            smoothing=0.25,
        ),
    )


@dataclass(frozen=True)
class BandSignal:
    """Normalized per-band energy and transient onset telemetry for a single audio frame."""

    band_id: str
    level: float
    raw_energy: float = 0.0
    baseline: float = 0.0
    flux: float = 0.0
    onset: bool = False
    onset_strength: float = 0.0

    def __post_init__(self) -> None:
        _require_non_empty_str(self.band_id, "BandSignal.band_id")
        level = _require_float(self.level, "BandSignal.level", min_value=0.0, max_value=1.0)
        raw_energy = _require_float(self.raw_energy, "BandSignal.raw_energy", min_value=0.0)
        baseline = _require_float(self.baseline, "BandSignal.baseline", min_value=0.0)
        flux = _require_float(self.flux, "BandSignal.flux", min_value=0.0)
        _require_bool(self.onset, "BandSignal.onset")
        onset_strength = _require_float(
            self.onset_strength, "BandSignal.onset_strength", min_value=0.0, max_value=1.0
        )
        object.__setattr__(self, "level", level)
        object.__setattr__(self, "raw_energy", raw_energy)
        object.__setattr__(self, "baseline", baseline)
        object.__setattr__(self, "flux", flux)
        object.__setattr__(self, "onset_strength", onset_strength)

    def to_dict(self) -> dict[str, Any]:
        return {
            "band_id": self.band_id,
            "level": self.level,
            "raw_energy": self.raw_energy,
            "baseline": self.baseline,
            "flux": self.flux,
            "onset": self.onset,
            "onset_strength": self.onset_strength,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> BandSignal:
        if not isinstance(data, Mapping):
            raise TypeError(f"BandSignal.from_dict expects mapping, got {type(data).__name__}")
        return cls(
            band_id=data["band_id"],
            level=data["level"],
            raw_energy=data.get("raw_energy", 0.0),
            baseline=data.get("baseline", 0.0),
            flux=data.get("flux", 0.0),
            onset=data.get("onset", False),
            onset_strength=data.get("onset_strength", 0.0),
        )


@dataclass(frozen=True)
class AudioFrame:
    """Single real-time audio analysis frame shared by DSP, compositor, and UI telemetry."""

    timestamp: float
    sample_rate: int = 48000
    rms: float = 0.0
    peak: float = 0.0
    bands: dict[str, BandSignal] = field(default_factory=dict)
    is_silent: bool = True
    source_connected: bool = True
    sequence: int = 0

    def __post_init__(self) -> None:
        ts = _require_float(self.timestamp, "AudioFrame.timestamp")
        _require_int(self.sample_rate, "AudioFrame.sample_rate", min_value=1)
        rms = _require_float(self.rms, "AudioFrame.rms", min_value=0.0, max_value=1.0)
        peak = _require_float(self.peak, "AudioFrame.peak", min_value=0.0, max_value=1.0)
        _require_bool(self.is_silent, "AudioFrame.is_silent")
        _require_bool(self.source_connected, "AudioFrame.source_connected")
        _require_int(self.sequence, "AudioFrame.sequence", min_value=0)

        if not isinstance(self.bands, Mapping):
            raise TypeError("AudioFrame.bands must be a mapping of band_id -> BandSignal")
        copied_bands: dict[str, BandSignal] = {}
        for key, sig in self.bands.items():
            _require_non_empty_str(key, "AudioFrame.bands key")
            if not isinstance(sig, BandSignal):
                raise TypeError(f"AudioFrame.bands[{key!r}] must be BandSignal, got {type(sig).__name__}")
            if sig.band_id != key:
                raise ValueError(f"AudioFrame.bands key {key!r} does not match signal.band_id {sig.band_id!r}")
            copied_bands[key] = sig
        object.__setattr__(self, "timestamp", ts)
        object.__setattr__(self, "rms", rms)
        object.__setattr__(self, "peak", peak)
        object.__setattr__(self, "bands", copied_bands)

    def band(self, band_id: str) -> BandSignal:
        """Return the signal for `band_id`, or a zero-energy fallback if not present."""
        existing = self.bands.get(band_id)
        if existing is not None:
            return existing
        return BandSignal(band_id=band_id, level=0.0)

    @classmethod
    def silent(
        cls,
        timestamp: float = 0.0,
        *,
        sample_rate: int = 48000,
        band_ids: Iterable[str] = (),
        source_connected: bool = True,
        sequence: int = 0,
    ) -> AudioFrame:
        return cls(
            timestamp=timestamp,
            sample_rate=sample_rate,
            rms=0.0,
            peak=0.0,
            bands={band_id: BandSignal(band_id=band_id, level=0.0) for band_id in band_ids},
            is_silent=True,
            source_connected=source_connected,
            sequence=sequence,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "sample_rate": self.sample_rate,
            "rms": self.rms,
            "peak": self.peak,
            "bands": {band_id: sig.to_dict() for band_id, sig in self.bands.items()},
            "is_silent": self.is_silent,
            "source_connected": self.source_connected,
            "sequence": self.sequence,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> AudioFrame:
        if not isinstance(data, Mapping):
            raise TypeError(f"AudioFrame.from_dict expects mapping, got {type(data).__name__}")
        raw_bands = data.get("bands", {})
        if not isinstance(raw_bands, Mapping):
            raise TypeError("AudioFrame.bands must be a mapping")
        parsed_bands = {
            band_id: BandSignal.from_dict(sig_data)
            for band_id, sig_data in raw_bands.items()
        }
        return cls(
            timestamp=data["timestamp"],
            sample_rate=data.get("sample_rate", 48000),
            rms=data.get("rms", 0.0),
            peak=data.get("peak", 0.0),
            bands=parsed_bands,
            is_silent=data.get("is_silent", True),
            source_connected=data.get("source_connected", True),
            sequence=data.get("sequence", 0),
        )


@dataclass(frozen=True)
class LayerSpec:
    """Declarative specification of one modular effect layer inside a Preset."""

    id: str
    type: str
    name: str = ""
    enabled: bool = True
    zone_id: str = "all"
    band_id: str | None = None
    color: RgbColor = field(default_factory=lambda: RgbColor(0, 212, 255))
    secondary_color: RgbColor | None = None
    brightness_cap: float = 1.0
    blend_mode: BlendMode = BlendMode.REPLACE
    params: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_non_empty_str(self.id, "LayerSpec.id")
        _require_non_empty_str(self.type, "LayerSpec.type")
        _require_str(self.name, "LayerSpec.name")
        _require_bool(self.enabled, "LayerSpec.enabled")
        _require_non_empty_str(self.zone_id, "LayerSpec.zone_id")
        if self.band_id is not None:
            _require_non_empty_str(self.band_id, "LayerSpec.band_id")

        parsed_color = RgbColor.parse(self.color)
        parsed_secondary = (
            None if self.secondary_color is None else RgbColor.parse(self.secondary_color)
        )
        cap = _require_float(self.brightness_cap, "LayerSpec.brightness_cap", min_value=0.0, max_value=1.0)

        if isinstance(self.blend_mode, BlendMode):
            mode = self.blend_mode
        elif isinstance(self.blend_mode, str):
            try:
                mode = BlendMode(self.blend_mode)
            except ValueError as exc:
                allowed = ", ".join(m.value for m in BlendMode)
                raise ValueError(
                    f"Unsupported blend_mode {self.blend_mode!r}; allowed zero-bleed modes: {allowed}"
                ) from exc
        else:
            raise TypeError(f"LayerSpec.blend_mode must be BlendMode or str, got {type(self.blend_mode).__name__}")

        if not isinstance(self.params, Mapping):
            raise TypeError(f"LayerSpec.params must be a mapping, got {type(self.params).__name__}")
        validated_params = _validate_json_value(dict(self.params), "LayerSpec.params")

        object.__setattr__(self, "name", self.name if self.name else self.id)
        object.__setattr__(self, "color", parsed_color)
        object.__setattr__(self, "secondary_color", parsed_secondary)
        object.__setattr__(self, "brightness_cap", cap)
        object.__setattr__(self, "blend_mode", mode)
        object.__setattr__(self, "params", validated_params)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "name": self.name,
            "enabled": self.enabled,
            "zone_id": self.zone_id,
            "band_id": self.band_id,
            "color": self.color.to_hex(),
            "secondary_color": None if self.secondary_color is None else self.secondary_color.to_hex(),
            "brightness_cap": self.brightness_cap,
            "blend_mode": self.blend_mode.value,
            "params": dict(self.params),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> LayerSpec:
        if not isinstance(data, Mapping):
            raise TypeError(f"LayerSpec.from_dict expects mapping, got {type(data).__name__}")
        raw_secondary = data.get("secondary_color")
        return cls(
            id=data["id"],
            type=data["type"],
            name=data.get("name", ""),
            enabled=data.get("enabled", True),
            zone_id=data.get("zone_id", "all"),
            band_id=data.get("band_id"),
            color=RgbColor.parse(data["color"]) if "color" in data else RgbColor(0, 212, 255),
            secondary_color=None if raw_secondary is None else RgbColor.parse(raw_secondary),
            brightness_cap=data.get("brightness_cap", 1.0),
            blend_mode=data.get("blend_mode", BlendMode.REPLACE),
            params=dict(data.get("params", {})),
        )


@dataclass(frozen=True)
class Preset:
    """Complete audio-reactive lighting preset shared across engine, disk, and Web UI."""

    id: str
    name: str
    description: str = ""
    gamma: float = 2.2
    master_brightness: float = 1.0
    fps: int = 60
    bands: tuple[BandConfig, ...] = field(default_factory=default_band_configs)
    layers: tuple[LayerSpec, ...] = ()
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        _require_non_empty_str(self.id, "Preset.id")
        _require_non_empty_str(self.name, "Preset.name")
        _require_str(self.description, "Preset.description")
        gamma = _require_float(self.gamma, "Preset.gamma", min_value=0.5, max_value=4.0)
        master_brightness = _require_float(
            self.master_brightness, "Preset.master_brightness", min_value=0.0, max_value=1.0
        )
        _require_int(self.fps, "Preset.fps", min_value=1, max_value=240)
        _require_int(self.schema_version, "Preset.schema_version", min_value=1)

        if isinstance(self.bands, (str, bytes, bytearray)) or not isinstance(self.bands, Sequence):
            raise TypeError("Preset.bands must be a sequence of BandConfig")
        coerced_bands = tuple(self.bands)
        seen_band_ids: set[str] = set()
        for band in coerced_bands:
            if not isinstance(band, BandConfig):
                raise TypeError(f"Preset.bands items must be BandConfig, got {type(band).__name__}")
            if band.id in seen_band_ids:
                raise ValueError(f"Duplicate BandConfig.id {band.id!r} in Preset {self.id!r}")
            seen_band_ids.add(band.id)

        if isinstance(self.layers, (str, bytes, bytearray)) or not isinstance(self.layers, Sequence):
            raise TypeError("Preset.layers must be a sequence of LayerSpec")
        coerced_layers = tuple(self.layers)
        seen_layer_ids: set[str] = set()
        for layer in coerced_layers:
            if not isinstance(layer, LayerSpec):
                raise TypeError(f"Preset.layers items must be LayerSpec, got {type(layer).__name__}")
            if layer.id in seen_layer_ids:
                raise ValueError(f"Duplicate LayerSpec.id {layer.id!r} in Preset {self.id!r}")
            seen_layer_ids.add(layer.id)

        object.__setattr__(self, "gamma", gamma)
        object.__setattr__(self, "master_brightness", master_brightness)
        object.__setattr__(self, "bands", coerced_bands)
        object.__setattr__(self, "layers", coerced_layers)

    def get_band(self, band_id: str) -> BandConfig:
        for band in self.bands:
            if band.id == band_id:
                return band
        raise KeyError(f"BandConfig {band_id!r} not found in preset {self.id!r}")

    def get_layer(self, layer_id: str) -> LayerSpec:
        for layer in self.layers:
            if layer.id == layer_id:
                return layer
        raise KeyError(f"LayerSpec {layer_id!r} not found in preset {self.id!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "gamma": self.gamma,
            "master_brightness": self.master_brightness,
            "fps": self.fps,
            "bands": [band.to_dict() for band in self.bands],
            "layers": [layer.to_dict() for layer in self.layers],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Preset:
        if not isinstance(data, Mapping):
            raise TypeError(f"Preset.from_dict expects mapping, got {type(data).__name__}")
        raw_bands = data.get("bands")
        if raw_bands is None:
            bands = default_band_configs()
        else:
            if not isinstance(raw_bands, Sequence) or isinstance(raw_bands, (str, bytes)):
                raise TypeError("Preset.bands must be a list of band mappings")
            bands = tuple(BandConfig.from_dict(item) for item in raw_bands)

        raw_layers = data.get("layers", ())
        if not isinstance(raw_layers, Sequence) or isinstance(raw_layers, (str, bytes)):
            raise TypeError("Preset.layers must be a list of layer mappings")
        layers = tuple(LayerSpec.from_dict(item) for item in raw_layers)

        return cls(
            id=data["id"],
            name=data["name"],
            description=data.get("description", ""),
            gamma=data.get("gamma", 2.2),
            master_brightness=data.get("master_brightness", 1.0),
            fps=data.get("fps", 60),
            bands=bands,
            layers=layers,
            schema_version=data.get("schema_version", SCHEMA_VERSION),
        )
