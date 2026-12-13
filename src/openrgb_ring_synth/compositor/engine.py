"""Zero-bleed layer compositor engine with brightness caps, master brightness, and gamma."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from openrgb_ring_synth.compositor.base import (
    EffectLayer,
    LayerOutput,
    require_bool,
    require_float,
    validate_dt,
)
from openrgb_ring_synth.compositor.registry import LayerRegistry, create_default_registry
from openrgb_ring_synth.models import (
    BLACK,
    AudioFrame,
    BlendMode,
    LayerSpec,
    Preset,
    RgbColor,
    Topology,
)


def apply_intensity_and_gamma(
    color: RgbColor,
    intensity: float,
    gamma: float = 1.0,
) -> RgbColor:
    """Scale locked `color` by `intensity` and apply perceptual `gamma` in one float pass.

    Performing intensity scaling and gamma encoding in a single floating-point
    step eliminates double-quantization hue drift, preserves exact base color
    ratios when `gamma == 1.0`, preserves `color.with_gamma(gamma)` ratios
    across all intensities, and keeps pure primary zero channels strictly `0`.
    """
    if not isinstance(color, RgbColor):
        raise TypeError(f"color must be RgbColor, got {type(color).__name__}")
    level = require_float(intensity, "intensity")
    g = require_float(gamma, "gamma", exclusive_min=0.0)
    clamped = max(0.0, min(1.0, level))
    if clamped <= 0.0 or color.is_black():
        return BLACK
    if g == 1.0:
        return RgbColor.clamped(color.r * clamped, color.g * clamped, color.b * clamped)
    return RgbColor.clamped(
        (((color.r / 255.0) * clamped) ** g) * 255.0,
        (((color.g / 255.0) * clamped) ** g) * 255.0,
        (((color.b / 255.0) * clamped) ** g) * 255.0,
    )


@dataclass(frozen=True)
class CompositedFrame:
    """Rendered frame output containing both pre-gamma UI preview and post-gamma LED RGB buffers."""

    preview_colors: tuple[RgbColor, ...]
    led_colors: tuple[RgbColor, ...]
    winning_layers: tuple[str | None, ...]
    preset_id: str
    timestamp: float
    blackout: bool = False

    def __len__(self) -> int:
        return len(self.led_colors)

    def to_preview_hex(self) -> list[str]:
        return [color.to_hex() for color in self.preview_colors]

    def to_led_hex(self) -> list[str]:
        return [color.to_hex() for color in self.led_colors]


class ZeroBleedCompositor:
    """Strict zero-bleed layer compositor enforcing discrete locked hues per LED.

    Every physical LED slot stores at most one locked base `RgbColor` and its
    linear intensity. RGB channels from distinct layers are NEVER added,
    averaged, screened, or linearly interpolated together:

    - `BlendMode.REPLACE`: when an upper layer's intensity exceeds
      `replace_cutoff` (and `brightness_cap > 0`), its locked color cleanly
      replaces the destination LED.
    - `BlendMode.FADE_BLACK`: when an upper layer overrides a distinct
      non-black hue, the destination LED attenuates purely toward `#000000`
      for `0 < alpha < fade_black_midpoint`, hits exact `#000000` at
      `alpha == fade_black_midpoint`, and rises purely in the upper layer's
      locked hue for `alpha > fade_black_midpoint`.
    """

    def __init__(
        self,
        preset: Preset,
        *,
        registry: LayerRegistry | None = None,
        replace_cutoff: float = 0.02,
        fade_black_midpoint: float = 0.5,
    ) -> None:
        if not isinstance(preset, Preset):
            raise TypeError(f"ZeroBleedCompositor requires Preset, got {type(preset).__name__}")
        if registry is not None and not isinstance(registry, LayerRegistry):
            raise TypeError(f"registry must be LayerRegistry or None, got {type(registry).__name__}")

        self._replace_cutoff: float = require_float(
            replace_cutoff,
            "replace_cutoff",
            min_value=0.0,
            exclusive_max=1.0,
        )
        self._fade_black_midpoint: float = require_float(
            fade_black_midpoint,
            "fade_black_midpoint",
            exclusive_min=0.0,
            exclusive_max=1.0,
        )
        self._registry: LayerRegistry = registry if registry is not None else create_default_registry()
        self._blackout: bool = False
        self._preset: Preset = preset
        self._layers: list[EffectLayer] = self._build_layers(preset)

    def _build_layers(self, preset: Preset) -> list[EffectLayer]:
        built: list[EffectLayer] = []
        for spec in preset.layers:
            built.append(self._registry.create(spec))
        return built

    @property
    def preset(self) -> Preset:
        return self._preset

    @property
    def registry(self) -> LayerRegistry:
        return self._registry

    @property
    def replace_cutoff(self) -> float:
        return self._replace_cutoff

    @property
    def fade_black_midpoint(self) -> float:
        return self._fade_black_midpoint

    @property
    def blackout_enabled(self) -> bool:
        return self._blackout

    def set_blackout(self, enabled: bool) -> None:
        """Enable or disable immediate all-black output override."""
        self._blackout = require_bool(enabled, "enabled")

    def set_master_brightness(self, brightness: float) -> Preset:
        """Update `preset.master_brightness` cleanly without resetting layer state."""
        validated = require_float(brightness, "master_brightness", min_value=0.0, max_value=1.0)
        self._preset = replace(self._preset, master_brightness=validated)
        return self._preset

    def set_gamma(self, gamma: float) -> Preset:
        """Update `preset.gamma` cleanly without resetting layer state."""
        validated = require_float(gamma, "gamma", min_value=0.5, max_value=4.0)
        self._preset = replace(self._preset, gamma=validated)
        return self._preset

    def set_preset(
        self,
        preset: Preset,
        *,
        preserve_matching_layers: bool = False,
    ) -> None:
        """Atomically swap the active preset; failures leave current state untouched."""
        if not isinstance(preset, Preset):
            raise TypeError(f"set_preset requires Preset, got {type(preset).__name__}")
        require_bool(preserve_matching_layers, "preserve_matching_layers")

        # Validate every layer spec against the registry BEFORE mutating any live layer.
        for spec in preset.layers:
            self._registry.validate_spec(spec)

        if not preserve_matching_layers:
            new_layers = self._build_layers(preset)
            self._preset = preset
            self._layers = new_layers
            return

        existing_by_id = {layer.spec.id: layer for layer in self._layers}
        # Pre-instantiate any newly added / type-changed layers first so swap stays atomic.
        staged_new: dict[str, EffectLayer] = {}
        for spec in preset.layers:
            current = existing_by_id.get(spec.id)
            if current is None or current.spec.type != spec.type:
                staged_new[spec.id] = self._registry.create(spec)

        final_layers: list[EffectLayer] = []
        for spec in preset.layers:
            if spec.id in staged_new:
                final_layers.append(staged_new[spec.id])
            else:
                reused = existing_by_id[spec.id]
                reused.update_spec(spec)
                final_layers.append(reused)

        self._preset = preset
        self._layers = final_layers

    def update_layer(self, layer_spec: LayerSpec) -> Preset:
        """Atomically update a single layer in-place (preserving phase when type matches)."""
        if not isinstance(layer_spec, LayerSpec):
            raise TypeError(f"update_layer requires LayerSpec, got {type(layer_spec).__name__}")

        target_idx: int | None = None
        for idx, existing in enumerate(self._preset.layers):
            if existing.id == layer_spec.id:
                target_idx = idx
                break
        if target_idx is None:
            raise KeyError(f"LayerSpec {layer_spec.id!r} not found in active preset {self._preset.id!r}")

        # Validate spec against registry before any mutation.
        self._registry.validate_spec(layer_spec)

        current_layer = self._layers[target_idx]
        if current_layer.spec.type == layer_spec.type:
            current_layer.update_spec(layer_spec)
            updated_layer = current_layer
        else:
            updated_layer = self._registry.create(layer_spec)

        new_specs = list(self._preset.layers)
        new_specs[target_idx] = layer_spec
        self._preset = replace(self._preset, layers=tuple(new_specs))
        self._layers[target_idx] = updated_layer
        return self._preset

    def update_layer_params(
        self,
        layer_id: str,
        params_patch: Mapping[str, Any],
    ) -> Preset:
        """Merge `params_patch` into an existing layer's params and apply atomically."""
        if not isinstance(params_patch, Mapping):
            raise TypeError(f"params_patch must be a mapping, got {type(params_patch).__name__}")
        existing = self._preset.get_layer(layer_id)
        merged_params = dict(existing.params)
        merged_params.update(params_patch)
        updated_spec = replace(existing, params=merged_params)
        return self.update_layer(updated_spec)

    def get_layer(self, layer_id: str) -> EffectLayer:
        """Return the live `EffectLayer` instance for `layer_id`."""
        for layer in self._layers:
            if layer.spec.id == layer_id:
                return layer
        raise KeyError(f"EffectLayer {layer_id!r} not found in compositor")

    def reset(self) -> None:
        """Reset animation state across all layers in the active preset."""
        for layer in self._layers:
            layer.reset()

    def render(
        self,
        dt: float,
        audio_frame: AudioFrame,
        topology: Topology,
    ) -> CompositedFrame:
        """Evaluate all enabled layers and emit zero-bleed pre-gamma and post-gamma frames."""
        delta = validate_dt(dt)
        if not isinstance(audio_frame, AudioFrame):
            raise TypeError(f"audio_frame must be AudioFrame, got {type(audio_frame).__name__}")
        if not isinstance(topology, Topology):
            raise TypeError(f"topology must be Topology, got {type(topology).__name__}")

        total_leds = topology.total_leds
        if self._blackout:
            black_buf = (BLACK,) * total_leds
            return CompositedFrame(
                preview_colors=black_buf,
                led_colors=black_buf,
                winning_layers=(None,) * total_leds,
                preset_id=self._preset.id,
                timestamp=audio_frame.timestamp,
                blackout=True,
            )

        slot_color: list[RgbColor | None] = [None] * total_leds
        slot_intensity: list[float] = [0.0] * total_leds
        slot_layer_id: list[str | None] = [None] * total_leds

        cutoff = self._replace_cutoff
        mid = self._fade_black_midpoint

        for layer in self._layers:
            spec = layer.spec
            if not spec.enabled:
                continue

            output = layer.render(delta, audio_frame, topology)
            if not isinstance(output, LayerOutput):
                raise TypeError(
                    f"Layer {spec.id!r} ({spec.type!r}) returned {type(output).__name__}; expected LayerOutput"
                )

            cap = spec.brightness_cap
            if cap <= 0.0 or not output:
                continue

            mode = spec.blend_mode
            layer_id = spec.id

            for led_idx, pixel in output.items():
                if led_idx < 0 or led_idx >= total_leds:
                    continue
                alpha = pixel.intensity
                if alpha <= 0.0:
                    continue

                if mode is BlendMode.REPLACE:
                    if alpha > cutoff:
                        slot_color[led_idx] = pixel.color
                        slot_intensity[led_idx] = alpha * cap
                        slot_layer_id[led_idx] = layer_id
                elif mode is BlendMode.FADE_BLACK:
                    dst_color = slot_color[led_idx]
                    dst_intensity = slot_intensity[led_idx]
                    if dst_color is None or dst_intensity <= 0.0 or dst_color.is_black():
                        if alpha > cutoff:
                            slot_color[led_idx] = pixel.color
                            slot_intensity[led_idx] = alpha * cap
                            slot_layer_id[led_idx] = layer_id
                    elif dst_color == pixel.color:
                        candidate = alpha * cap
                        if candidate > dst_intensity:
                            slot_intensity[led_idx] = candidate
                            slot_layer_id[led_idx] = layer_id
                    else:
                        if alpha < mid:
                            attenuation = 1.0 - (alpha / mid)
                            slot_intensity[led_idx] = dst_intensity * attenuation
                        elif alpha == mid:
                            slot_color[led_idx] = None
                            slot_intensity[led_idx] = 0.0
                            slot_layer_id[led_idx] = None
                        else:
                            rise = (alpha - mid) / (1.0 - mid)
                            slot_color[led_idx] = pixel.color
                            slot_intensity[led_idx] = rise * cap
                            slot_layer_id[led_idx] = layer_id
                else:  # pragma: no cover - BlendMode enum enforces REPLACE / FADE_BLACK
                    raise ValueError(f"Unsupported blend mode {mode!r}")

        master = self._preset.master_brightness
        gamma = self._preset.gamma

        preview_colors: list[RgbColor] = [BLACK] * total_leds
        led_colors: list[RgbColor] = [BLACK] * total_leds
        final_winners: list[str | None] = [None] * total_leds

        if master > 0.0:
            for idx in range(total_leds):
                base = slot_color[idx]
                eff = slot_intensity[idx] * master
                if base is None or eff <= 0.0 or base.is_black():
                    continue
                preview_c = apply_intensity_and_gamma(base, eff, 1.0)
                led_c = apply_intensity_and_gamma(base, eff, gamma)
                preview_colors[idx] = preview_c
                led_colors[idx] = led_c
                if not (preview_c.is_black() and led_c.is_black()):
                    final_winners[idx] = slot_layer_id[idx]

        return CompositedFrame(
            preview_colors=tuple(preview_colors),
            led_colors=tuple(led_colors),
            winning_layers=tuple(final_winners),
            preset_id=self._preset.id,
            timestamp=audio_frame.timestamp,
            blackout=False,
        )
