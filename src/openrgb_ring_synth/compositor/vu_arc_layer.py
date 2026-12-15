"""Circular ring-aware VU meter arc effect layer with optional peak-hold dot."""

from __future__ import annotations

import math

from openrgb_ring_synth.compositor.base import (
    EffectLayer,
    LayerOutput,
    LayerPixel,
    LayerTypeInfo,
    ParamSchema,
    ParamType,
    merge_layer_pixel,
    safe_resolve_zone_rings,
)
from openrgb_ring_synth.models import AudioFrame, BlendMode, LayerSpec, RingZone, Topology
from openrgb_ring_synth.topology.geometry import angular_distance, logical_order

_RELEASE_RATE = 6.5


class VuArcLayer(EffectLayer):
    """Circular audio-level VU arc growing smoothly around each target ring.

    Supports mirrored dual-side growth (`mirror`), clockwise (`clockwise`), or
    counter-clockwise (`counter_clockwise`) arcs plus a crisp peak-hold dot in
    `spec.secondary_color` (or `spec.color` when unset). Strictly maintains
    locked base hues with zero cross-channel blending.
    """

    layer_type = "vu_arc"
    metadata = LayerTypeInfo(
        layer_type="vu_arc",
        display_name="VU Ring",
        description=(
            "Circular audio level meter that fills each ring smoothly with band "
            "energy and holds a crisp peak dot."
        ),
        supports_band=True,
        supports_secondary_color=True,
        default_blend_mode=BlendMode.REPLACE,
        params=(
            ParamSchema(
                name="mode",
                label="Meter Style",
                value_type=ParamType.ENUM,
                default="mirror",
                choices=("mirror", "clockwise", "counter_clockwise"),
                description="Arc growth geometry: symmetric mirror, clockwise, or counter-clockwise.",
            ),
            ParamSchema(
                name="sensitivity",
                label="Sensitivity",
                value_type=ParamType.FLOAT,
                default=1.35,
                min_value=0.25,
                max_value=4.0,
                step=0.05,
                description="Audio level multiplier controlling how easily the meter reaches full ring.",
            ),
            ParamSchema(
                name="floor_level",
                label="Idle Glow",
                value_type=ParamType.FLOAT,
                default=0.08,
                min_value=0.0,
                max_value=0.5,
                step=0.02,
                description="Minimum arc fill kept lit when audio is quiet (0.0 = dark when silent).",
            ),
            ParamSchema(
                name="peak_hold_ms",
                label="Peak Hold",
                value_type=ParamType.FLOAT,
                default=240.0,
                min_value=0.0,
                max_value=2000.0,
                step=20.0,
                unit="ms",
                description="How long the peak dot holds before falling (0 disables peak dot).",
            ),
            ParamSchema(
                name="peak_decay",
                label="Peak Fall Speed",
                value_type=ParamType.FLOAT,
                default=1.4,
                min_value=0.1,
                max_value=6.0,
                step=0.1,
                unit="1/s",
                description="Rate at which the peak-hold dot falls back toward the active bar.",
            ),
            ParamSchema(
                name="origin_offset",
                label="Start Angle",
                value_type=ParamType.FLOAT,
                default=0.5,
                min_value=0.0,
                max_value=1.0,
                step=0.05,
                unit="turn",
                description="Starting point around the ring (0.0 = top, 0.5 = bottom).",
            ),
        ),
    )

    def __init__(self, spec: LayerSpec) -> None:
        super().__init__(spec)
        self._smoothed_fill: float = 0.0
        self._peak_fill: float = 0.0
        self._peak_hold_remaining_ms: float = 0.0

    @property
    def current_fill(self) -> float:
        return self._smoothed_fill

    @property
    def peak_fill(self) -> float:
        return self._peak_fill

    def reset(self) -> None:
        self._smoothed_fill = 0.0
        self._peak_fill = 0.0
        self._peak_hold_remaining_ms = 0.0

    def _render_ring(
        self,
        pixels: dict[int, LayerPixel],
        ring: RingZone,
        *,
        fill: float,
        peak: float,
        mode: str,
        origin_offset: float,
        show_peak: bool,
    ) -> None:
        order = logical_order(ring)
        n = len(order)
        if n == 0:
            return

        bar_color = self._spec.color
        peak_color = self._spec.secondary_color or bar_color
        origin_idx = (origin_offset % 1.0) * n

        if mode == "mirror":
            half_span = max(1.0, n / 2.0)
            fill_leds = fill * half_span
            if fill_leds > 0.0:
                for idx, phys_led in enumerate(order):
                    dist = angular_distance(ring, float(idx), origin_idx)
                    if dist < fill_leds:
                        edge = min(1.0, fill_leds - dist)
                        intensity = 0.25 + 0.75 * edge
                        merge_layer_pixel(pixels, phys_led, bar_color, intensity)
            if show_peak and peak > 0.0:
                peak_leds = min(half_span, peak * half_span)
                if ring.is_ring:
                    left_pos = int(round(origin_idx - peak_leds)) % n
                    right_pos = int(round(origin_idx + peak_leds)) % n
                    pixels[order[left_pos]] = LayerPixel(color=peak_color, intensity=1.0)
                    pixels[order[right_pos]] = LayerPixel(color=peak_color, intensity=1.0)
                else:
                    left_pos = max(0, min(n - 1, int(round(origin_idx - peak_leds))))
                    right_pos = max(0, min(n - 1, int(round(origin_idx + peak_leds))))
                    pixels[order[left_pos]] = LayerPixel(color=peak_color, intensity=1.0)
                    pixels[order[right_pos]] = LayerPixel(color=peak_color, intensity=1.0)
            return

        direction = 1 if mode == "clockwise" else -1
        fill_leds = fill * n
        if fill_leds > 0.0:
            for idx, phys_led in enumerate(order):
                if ring.is_ring:
                    dist = ((idx - origin_idx) * direction) % n
                else:
                    raw = (idx - origin_idx) * direction
                    if raw < 0.0:
                        continue
                    dist = raw
                if dist < fill_leds:
                    edge = min(1.0, fill_leds - dist)
                    intensity = 0.25 + 0.75 * edge
                    merge_layer_pixel(pixels, phys_led, bar_color, intensity)

        if show_peak and peak > 0.0:
            peak_offset = min(float(n - 1), peak * n)
            if ring.is_ring:
                peak_idx = int(round(origin_idx + direction * peak_offset)) % n
            else:
                peak_idx = max(0, min(n - 1, int(round(origin_idx + direction * peak_offset))))
            pixels[order[peak_idx]] = LayerPixel(color=peak_color, intensity=1.0)

    def render(
        self,
        dt: float,
        audio_frame: AudioFrame,
        topology: Topology,
    ) -> LayerOutput:
        delta = self._validate_render_args(dt, audio_frame, topology)
        mode: str = self._params["mode"]
        sensitivity: float = self._params["sensitivity"]
        floor_level: float = self._params["floor_level"]
        peak_hold_ms: float = self._params["peak_hold_ms"]
        peak_decay: float = self._params["peak_decay"]
        origin_offset: float = self._params["origin_offset"]

        raw_level = 0.0
        if self._spec.band_id is not None:
            sig = audio_frame.band(self._spec.band_id)
            raw_level = max(sig.level, 0.85 * sig.onset_strength if sig.onset else 0.0)
        else:
            raw_level = min(1.0, audio_frame.rms * 2.5)

        target_fill = min(1.0, max(floor_level, floor_level + (1.0 - floor_level) * raw_level * sensitivity))

        if target_fill >= self._smoothed_fill or delta <= 0.0:
            self._smoothed_fill = target_fill
        else:
            decay = math.exp(-_RELEASE_RATE * delta)
            self._smoothed_fill = target_fill + (self._smoothed_fill - target_fill) * decay

        if self._smoothed_fill >= self._peak_fill:
            self._peak_fill = self._smoothed_fill
            self._peak_hold_remaining_ms = peak_hold_ms
        elif delta > 0.0:
            dt_ms = delta * 1000.0
            if self._peak_hold_remaining_ms > 0.0:
                self._peak_hold_remaining_ms = max(0.0, self._peak_hold_remaining_ms - dt_ms)
            else:
                self._peak_fill = max(self._smoothed_fill, self._peak_fill - peak_decay * delta)

        rings = safe_resolve_zone_rings(topology, self._spec.zone_id)
        if not rings:
            return LayerOutput.empty()

        show_peak = peak_hold_ms > 0.0 and self._peak_fill > floor_level + 0.02
        if self._smoothed_fill <= 0.0 and not show_peak:
            return LayerOutput.empty()

        pixels: dict[int, LayerPixel] = {}
        for ring in rings:
            self._render_ring(
                pixels,
                ring,
                fill=self._smoothed_fill,
                peak=self._peak_fill,
                mode=mode,
                origin_offset=origin_offset,
                show_peak=show_peak,
            )

        return LayerOutput(pixels)
