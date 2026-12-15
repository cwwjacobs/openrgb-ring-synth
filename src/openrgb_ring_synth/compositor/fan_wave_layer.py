"""Multi-fan traveling cascade / breathing wave effect layer with locked hue."""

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
from openrgb_ring_synth.topology.geometry import logical_order


def _assign_ring_slots(rings: tuple[RingZone, ...], phase_mode: str) -> tuple[list[int], int]:
    """Map each ring to its wave phase slot index and total slot count."""
    if phase_mode == "in_sync":
        return [0] * len(rings), 1
    if phase_mode == "per_ring":
        return list(range(len(rings))), max(1, len(rings))

    # per_fan: group rings sharing a fan group so inner + outer of each fan breathe together.
    group_to_slot: dict[str, int] = {}
    slots: list[int] = []
    for ring in rings:
        key = ring.group if ring.group else ring.id
        if key not in group_to_slot:
            group_to_slot[key] = len(group_to_slot)
        slots.append(group_to_slot[key])
    return slots, max(1, len(group_to_slot))


class FanWaveLayer(EffectLayer):
    """Smooth traveling brightness wave cascading across fans or rings.

    Uses a raised-cosine wave envelope strictly modulating brightness of
    `spec.color` without hue shift, with optional audio speed & crest lift.
    """

    layer_type = "fan_wave"
    metadata = LayerTypeInfo(
        layer_type="fan_wave",
        display_name="Fan Cascade",
        description=(
            "Smooth traveling wave or breathing pulse flowing across fan groups "
            "from Fan 1 to Fan N with optional audio energy boost."
        ),
        supports_band=True,
        supports_secondary_color=False,
        default_blend_mode=BlendMode.REPLACE,
        params=(
            ParamSchema(
                name="speed",
                label="Wave Speed",
                value_type=ParamType.FLOAT,
                default=0.45,
                min_value=0.0,
                max_value=5.0,
                step=0.05,
                unit="cyc/s",
                description="Traveling wave speed in full cycles per second.",
            ),
            ParamSchema(
                name="direction",
                label="Flow Direction",
                value_type=ParamType.ENUM,
                default=1,
                choices=(-1, 1),
                description="Cascade travel direction: 1 = forward (Fan 1 -> N), -1 = reverse.",
            ),
            ParamSchema(
                name="wavelength",
                label="Wave Spread",
                value_type=ParamType.FLOAT,
                default=1.0,
                min_value=0.25,
                max_value=4.0,
                step=0.05,
                description="Span of one wave cycle relative to the total number of fans/rings.",
            ),
            ParamSchema(
                name="min_brightness",
                label="Trough Glow",
                value_type=ParamType.FLOAT,
                default=0.12,
                min_value=0.0,
                max_value=0.9,
                step=0.05,
                description="Minimum brightness in wave troughs.",
            ),
            ParamSchema(
                name="audio_boost",
                label="Audio Energy Lift",
                value_type=ParamType.FLOAT,
                default=0.55,
                min_value=0.0,
                max_value=1.5,
                step=0.05,
                description="How strongly bound band energy accelerates and brightens the wave.",
            ),
            ParamSchema(
                name="phase_mode",
                label="Sync Mode",
                value_type=ParamType.ENUM,
                default="per_fan",
                choices=("per_fan", "per_ring", "in_sync"),
                description="Phase offset across whole fans, individual rings, or all fans breathing in sync.",
            ),
        ),
    )

    def __init__(self, spec: LayerSpec) -> None:
        super().__init__(spec)
        self._phase: float = 0.0
        self._energy_env: float = 0.0

    @property
    def phase(self) -> float:
        return self._phase

    def reset(self) -> None:
        self._phase = 0.0
        self._energy_env = 0.0

    def render(
        self,
        dt: float,
        audio_frame: AudioFrame,
        topology: Topology,
    ) -> LayerOutput:
        delta = self._validate_render_args(dt, audio_frame, topology)
        speed: float = self._params["speed"]
        direction: int = self._params["direction"]
        wavelength: float = self._params["wavelength"]
        min_brightness: float = self._params["min_brightness"]
        audio_boost: float = self._params["audio_boost"]
        phase_mode: str = self._params["phase_mode"]

        level = 0.0
        if self._spec.band_id is not None:
            sig = audio_frame.band(self._spec.band_id)
            level = max(sig.level, 0.75 * sig.onset_strength if sig.onset else 0.0)

        if level >= self._energy_env or delta <= 0.0:
            self._energy_env = level
        else:
            self._energy_env = level + (self._energy_env - level) * math.exp(-5.0 * delta)

        if delta > 0.0:
            eff_speed = speed * (1.0 + 0.85 * audio_boost * self._energy_env)
            self._phase = (self._phase + eff_speed * delta) % 1.0

        rings = safe_resolve_zone_rings(topology, self._spec.zone_id)
        if not rings:
            return LayerOutput.empty()

        slots, slot_count = _assign_ring_slots(rings, phase_mode)
        pixels: dict[int, LayerPixel] = {}
        span = max(0.25, wavelength)

        for ring, slot in zip(rings, slots):
            slot_norm = (slot / float(slot_count)) if slot_count > 1 else 0.0
            wave_angle = 2.0 * math.pi * ((slot_norm / span) - direction * self._phase)
            wave = 0.5 * (1.0 + math.cos(wave_angle))
            # Soft sharpen for cleaner visual contrast between crest and trough
            shaped = wave ** 1.35
            lift = min(1.0, audio_boost * 0.35 * self._energy_env)
            intensity = min(1.0, max(0.0, min_brightness + (1.0 - min_brightness) * shaped + lift * (1.0 - min_brightness) * 0.5))
            if intensity <= 0.0:
                continue
            for led_idx in logical_order(ring):
                merge_layer_pixel(pixels, led_idx, self._spec.color, intensity)

        return LayerOutput(pixels)
