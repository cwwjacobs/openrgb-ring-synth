"""Pluggable effect layer base contracts, sparse pixel output, and UI parameter schemas."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from enum import Enum
import math
from typing import Any, ClassVar

from openrgb_ring_synth.models import (
    AudioFrame,
    BlendMode,
    LayerSpec,
    RgbColor,
    RingZone,
    Topology,
)
from openrgb_ring_synth.topology.geometry import resolve_zone_leds, resolve_zone_rings


def require_bool(value: Any, name: str) -> bool:
    """Validate that `value` is strictly a `bool`."""
    if not isinstance(value, bool):
        raise TypeError(f"{name} must be a bool, got {type(value).__name__}")
    return value


def require_int(
    value: Any,
    name: str,
    *,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int:
    """Validate an `int` while explicitly rejecting `bool`."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an int, got {type(value).__name__}")
    if min_value is not None and value < min_value:
        raise ValueError(f"{name} must be >= {min_value}, got {value}")
    if max_value is not None and value > max_value:
        raise ValueError(f"{name} must be <= {max_value}, got {value}")
    return value


def require_float(
    value: Any,
    name: str,
    *,
    min_value: float | None = None,
    max_value: float | None = None,
    exclusive_min: float | None = None,
    exclusive_max: float | None = None,
) -> float:
    """Validate a finite numeric value while explicitly rejecting `bool`."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number, got {type(value).__name__}")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite, got {value!r}")
    if exclusive_min is not None and result <= exclusive_min:
        raise ValueError(f"{name} must be > {exclusive_min}, got {result}")
    if exclusive_max is not None and result >= exclusive_max:
        raise ValueError(f"{name} must be < {exclusive_max}, got {result}")
    if min_value is not None and result < min_value:
        raise ValueError(f"{name} must be >= {min_value}, got {result}")
    if max_value is not None and result > max_value:
        raise ValueError(f"{name} must be <= {max_value}, got {result}")
    return result


def validate_dt(dt: float) -> float:
    """Validate frame delta-time `dt` in seconds (finite and >= 0.0)."""
    return require_float(dt, "dt", min_value=0.0)


def safe_resolve_zone_rings(topology: Topology, zone_id: str) -> tuple[RingZone, ...]:
    """Resolve `zone_id` into target rings, returning empty tuple if absent in `topology`."""
    try:
        return resolve_zone_rings(topology, zone_id)
    except KeyError:
        return ()


def safe_resolve_zone_leds(topology: Topology, zone_id: str) -> tuple[int, ...]:
    """Resolve `zone_id` into deduplicated physical LED indices, or empty tuple if absent."""
    try:
        return resolve_zone_leds(topology, zone_id)
    except KeyError:
        return ()


@dataclass(frozen=True, slots=True)
class LayerPixel:
    """Single LED contribution keeping locked base hue strictly separate from intensity.

    Keeping `color` unscaled and carrying `intensity` separately in `[0.0, 1.0]`
    guarantees brightness scaling, caps, and gamma never cause hue drift or
    cross-color channel bleed.
    """

    color: RgbColor
    intensity: float

    def __post_init__(self) -> None:
        if not isinstance(self.color, RgbColor):
            raise TypeError(f"LayerPixel.color must be RgbColor, got {type(self.color).__name__}")
        validated = require_float(
            self.intensity,
            "LayerPixel.intensity",
            min_value=0.0,
            max_value=1.0,
        )
        object.__setattr__(self, "intensity", validated)

    def as_tuple(self) -> tuple[RgbColor, float]:
        return (self.color, self.intensity)


def merge_layer_pixel(
    pixels: dict[int, LayerPixel],
    led_idx: int,
    color: RgbColor,
    intensity: float,
) -> None:
    """Merge a pixel contribution into `pixels` without ever mixing RGB channels.

    When multiple elements inside one layer (for example overlapping comets) touch
    the same LED, the stronger intensity wins cleanly so intra-layer output never
    blends distinct hues or exceeds `1.0`.
    """
    idx = require_int(led_idx, "led_idx", min_value=0)
    clamped = min(1.0, max(0.0, require_float(intensity, "intensity")))
    if clamped <= 0.0:
        return
    existing = pixels.get(idx)
    if existing is None or clamped > existing.intensity:
        pixels[idx] = LayerPixel(color=color, intensity=clamped)


class LayerOutput(Mapping[int, LayerPixel]):
    """Immutable sparse mapping from physical LED index to `(RgbColor, intensity)`."""

    __slots__ = ("_pixels",)

    def __init__(
        self,
        pixels: Mapping[int, LayerPixel | tuple[RgbColor, float]] | None = None,
    ) -> None:
        normalized: dict[int, LayerPixel] = {}
        if pixels is not None:
            if not isinstance(pixels, Mapping):
                raise TypeError(f"LayerOutput expects a mapping, got {type(pixels).__name__}")
            for led_idx, entry in pixels.items():
                idx = require_int(led_idx, "LayerOutput led_idx", min_value=0)
                if isinstance(entry, LayerPixel):
                    pixel = entry
                elif isinstance(entry, tuple) and len(entry) == 2:
                    pixel = LayerPixel(color=entry[0], intensity=entry[1])
                else:
                    raise TypeError(
                        "LayerOutput values must be LayerPixel or (RgbColor, float) tuple, "
                        f"got {type(entry).__name__}"
                    )
                if pixel.intensity > 0.0:
                    normalized[idx] = pixel
        self._pixels = normalized

    @classmethod
    def empty(cls) -> LayerOutput:
        return cls()

    @classmethod
    def from_uniform(
        cls,
        led_indices: Iterable[int],
        color: RgbColor,
        intensity: float,
    ) -> LayerOutput:
        """Build a uniform-intensity sparse output across `led_indices`."""
        pixel = LayerPixel(color=color, intensity=intensity)
        if pixel.intensity <= 0.0:
            return cls.empty()
        out: dict[int, LayerPixel] = {}
        for led_idx in led_indices:
            idx = require_int(led_idx, "led_idx", min_value=0)
            out[idx] = pixel
        return cls(out)

    @property
    def pixels(self) -> dict[int, LayerPixel]:
        """Return a shallow copy of the underlying sparse pixel map."""
        return dict(self._pixels)

    def __getitem__(self, key: int) -> LayerPixel:
        return self._pixels[key]

    def __iter__(self) -> Iterator[int]:
        return iter(self._pixels)

    def __len__(self) -> int:
        return len(self._pixels)

    def __repr__(self) -> str:
        return f"LayerOutput(count={len(self._pixels)})"

    def __eq__(self, other: object) -> bool:
        if isinstance(other, LayerOutput):
            return self._pixels == other._pixels
        return NotImplemented


class ParamType(str, Enum):
    """Standardized UI control value types exposed by layer metadata."""

    FLOAT = "float"
    INT = "int"
    BOOL = "bool"
    ENUM = "enum"
    STRING = "string"


@dataclass(frozen=True)
class ParamSchema:
    """Declarative parameter specification used for validation and dynamic UI rendering."""

    name: str
    label: str
    value_type: ParamType
    default: Any
    min_value: float | int | None = None
    max_value: float | int | None = None
    step: float | int | None = None
    choices: tuple[Any, ...] = ()
    unit: str = ""
    description: str = ""
    nullable: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("ParamSchema.name must be a non-empty string")
        if not isinstance(self.label, str) or not self.label.strip():
            raise ValueError("ParamSchema.label must be a non-empty string")
        if not isinstance(self.value_type, ParamType):
            raise TypeError(f"ParamSchema.value_type must be ParamType, got {type(self.value_type).__name__}")
        require_bool(self.nullable, "ParamSchema.nullable")
        if self.value_type is ParamType.ENUM and not self.choices:
            raise ValueError(f"ParamSchema {self.name!r} with type ENUM must define non-empty choices")
        # Guarantee the declared default satisfies its own schema constraints.
        validated_default = self.validate(self.default)
        object.__setattr__(self, "default", validated_default)

    def validate(self, value: Any) -> Any:
        """Validate and normalize a parameter value according to this schema."""
        if value is None:
            if self.nullable:
                return None
            raise TypeError(f"Parameter {self.name!r} does not allow None")

        if self.value_type is ParamType.BOOL:
            return require_bool(value, f"param.{self.name}")

        if self.value_type is ParamType.INT:
            min_v = None if self.min_value is None else int(self.min_value)
            max_v = None if self.max_value is None else int(self.max_value)
            val = require_int(value, f"param.{self.name}", min_value=min_v, max_value=max_v)
            if self.choices and not any(
                not isinstance(c, bool) and c == val for c in self.choices
            ):
                raise ValueError(f"param.{self.name} must be one of {self.choices!r}, got {val!r}")
            return val

        if self.value_type is ParamType.FLOAT:
            min_v = None if self.min_value is None else float(self.min_value)
            max_v = None if self.max_value is None else float(self.max_value)
            val = require_float(value, f"param.{self.name}", min_value=min_v, max_value=max_v)
            if self.choices and not any(
                not isinstance(c, bool) and float(c) == val for c in self.choices
            ):
                raise ValueError(f"param.{self.name} must be one of {self.choices!r}, got {val!r}")
            return val

        if self.value_type is ParamType.ENUM:
            for choice in self.choices:
                if type(choice) is type(value) and choice == value:
                    return choice
            raise ValueError(f"param.{self.name} must be one of {self.choices!r}, got {value!r}")

        if self.value_type is ParamType.STRING:
            if not isinstance(value, str):
                raise TypeError(f"param.{self.name} must be a str, got {type(value).__name__}")
            if self.choices and value not in self.choices:
                raise ValueError(f"param.{self.name} must be one of {self.choices!r}, got {value!r}")
            return value

        raise ValueError(f"Unsupported ParamType {self.value_type!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "type": self.value_type.value,
            "default": self.default,
            "min": self.min_value,
            "max": self.max_value,
            "step": self.step,
            "choices": list(self.choices),
            "unit": self.unit,
            "description": self.description,
            "nullable": self.nullable,
        }


@dataclass(frozen=True)
class LayerTypeInfo:
    """Self-describing layer type descriptor for registry discovery and Web UI forms."""

    layer_type: str
    display_name: str
    description: str
    supports_band: bool = True
    supports_secondary_color: bool = False
    default_blend_mode: BlendMode = BlendMode.REPLACE
    params: tuple[ParamSchema, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.layer_type, str) or not self.layer_type.strip():
            raise ValueError("LayerTypeInfo.layer_type must be a non-empty string")
        if not isinstance(self.display_name, str) or not self.display_name.strip():
            raise ValueError("LayerTypeInfo.display_name must be a non-empty string")
        if not isinstance(self.description, str):
            raise TypeError("LayerTypeInfo.description must be a str")
        require_bool(self.supports_band, "LayerTypeInfo.supports_band")
        require_bool(self.supports_secondary_color, "LayerTypeInfo.supports_secondary_color")
        if not isinstance(self.default_blend_mode, BlendMode):
            raise TypeError("LayerTypeInfo.default_blend_mode must be BlendMode")
        seen: set[str] = set()
        for schema in self.params:
            if not isinstance(schema, ParamSchema):
                raise TypeError(f"LayerTypeInfo.params items must be ParamSchema, got {type(schema).__name__}")
            if schema.name in seen:
                raise ValueError(f"Duplicate ParamSchema.name {schema.name!r} in {self.layer_type!r}")
            seen.add(schema.name)

    def default_params(self) -> dict[str, Any]:
        return {schema.name: schema.default for schema in self.params}

    def validate_params(
        self,
        raw_params: Mapping[str, Any],
        *,
        strict: bool = False,
    ) -> dict[str, Any]:
        """Merge defaults with `raw_params` and validate all declared parameter values."""
        if not isinstance(raw_params, Mapping):
            raise TypeError(f"Layer params must be a mapping, got {type(raw_params).__name__}")
        schema_by_name = {schema.name: schema for schema in self.params}
        if strict:
            unknown = sorted(set(raw_params.keys()) - set(schema_by_name.keys()))
            if unknown:
                raise ValueError(
                    f"Unknown parameter(s) for layer type {self.layer_type!r}: {', '.join(unknown)}"
                )
        resolved: dict[str, Any] = {}
        for name, schema in schema_by_name.items():
            if name in raw_params:
                resolved[name] = schema.validate(raw_params[name])
            else:
                resolved[name] = schema.default
        return resolved

    def to_dict(self) -> dict[str, Any]:
        return {
            "layer_type": self.layer_type,
            "display_name": self.display_name,
            "description": self.description,
            "supports_band": self.supports_band,
            "supports_secondary_color": self.supports_secondary_color,
            "default_blend_mode": self.default_blend_mode.value,
            "params": [schema.to_dict() for schema in self.params],
        }


class EffectLayer(ABC):
    """Abstract base class for all modular, pluggable audio-reactive effect layers."""

    layer_type: ClassVar[str]
    metadata: ClassVar[LayerTypeInfo]

    def __init__(self, spec: LayerSpec) -> None:
        if not isinstance(spec, LayerSpec):
            raise TypeError(f"EffectLayer requires LayerSpec, got {type(spec).__name__}")
        if spec.type != self.layer_type:
            raise ValueError(
                f"{type(self).__name__} expects spec.type == {self.layer_type!r}, got {spec.type!r}"
            )
        self._spec: LayerSpec = spec
        self._params: dict[str, Any] = self.metadata.validate_params(spec.params)

    @property
    def spec(self) -> LayerSpec:
        return self._spec

    @property
    def params(self) -> dict[str, Any]:
        """Return a copy of the validated parameter dictionary."""
        return dict(self._params)

    def update_spec(self, spec: LayerSpec) -> None:
        """Atomically validate and apply an updated `LayerSpec` while preserving state."""
        if not isinstance(spec, LayerSpec):
            raise TypeError(f"update_spec requires LayerSpec, got {type(spec).__name__}")
        if spec.type != self.layer_type:
            raise ValueError(
                f"Cannot update {type(self).__name__} ({self.layer_type!r}) with spec.type={spec.type!r}"
            )
        new_params = self.metadata.validate_params(spec.params)
        old_spec = self._spec
        old_params = self._params
        self._spec = spec
        self._params = new_params
        self._on_spec_updated(old_spec, old_params)

    def _on_spec_updated(self, old_spec: LayerSpec, old_params: Mapping[str, Any]) -> None:
        """Optional hook for subclasses to reconcile live state after `update_spec`."""

    def _validate_render_args(
        self,
        dt: float,
        audio_frame: AudioFrame,
        topology: Topology,
    ) -> float:
        delta = validate_dt(dt)
        if not isinstance(audio_frame, AudioFrame):
            raise TypeError(f"audio_frame must be AudioFrame, got {type(audio_frame).__name__}")
        if not isinstance(topology, Topology):
            raise TypeError(f"topology must be Topology, got {type(topology).__name__}")
        return delta

    @abstractmethod
    def reset(self) -> None:
        """Reset all mutable animation state to deterministic initial conditions."""

    @abstractmethod
    def render(
        self,
        dt: float,
        audio_frame: AudioFrame,
        topology: Topology,
    ) -> LayerOutput:
        """Advance layer state by `dt` seconds and return sparse locked-hue LED output."""
