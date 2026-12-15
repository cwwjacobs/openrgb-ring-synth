"""Zero-bleed circular Audio Bubbles effect layer inspired by OpenRGB Audio Bubbles."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import math
import random
from typing import Any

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
from openrgb_ring_synth.models import AudioFrame, BlendMode, LayerSpec, RgbColor, RingZone, Topology
from openrgb_ring_synth.topology.geometry import angular_distance, logical_order


@dataclass
class _Bubble:
    fan_slot: int | None  # None = draw on all fans; int = specific fan group index
    center_norm: float
    age_s: float
    lifetime_s: float
    max_radius: float  # normalized against half-ring (0..1)
    strength: float
    color: RgbColor


def _group_rings_by_fan(rings: tuple[RingZone, ...]) -> list[tuple[RingZone, ...]]:
    grouped: dict[str, list[RingZone]] = {}
    order: list[str] = []
    for ring in rings:
        key = ring.group if ring.group else ring.id
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        grouped[key].append(ring)
    return [tuple(grouped[k]) for k in order]


class AudioBubblesLayer(EffectLayer):
    """Expanding circular sound bubbles with strictly locked zero-bleed hues.

    Spawns crisp expanding bubbles across fans when the bound audio band hits
    onsets or rises above `min_level`. Each bubble starts as a pinpoint LED,
    expands outward (as a hollow ring shell or filled orb), and pops cleanly.
    Overlapping bubbles resolve strictly by intensity priority — never mixing
    RGB channels into muddy intermediate colors.
    """

    layer_type = "audio_bubbles"
    metadata = LayerTypeInfo(
        layer_type="audio_bubbles",
        display_name="Audio Bubbles",
        description=(
            "Spawns expanding audio-reactive bubbles across fans with zero color bleed. "
            "Supports hollow expanding bubble rings, per-fan scatter, and hit accent colors."
        ),
        supports_band=True,
        supports_secondary_color=True,
        default_blend_mode=BlendMode.REPLACE,
        params=(
            ParamSchema(
                name="expand_speed",
                label="Expand Speed",
                value_type=ParamType.FLOAT,
                default=1.15,
                min_value=0.2,
                max_value=4.0,
                step=0.05,
                unit="x",
                description="How quickly each bubble expands and pops.",
            ),
            ParamSchema(
                name="max_radius",
                label="Bubble Size",
                value_type=ParamType.FLOAT,
                default=0.72,
                min_value=0.2,
                max_value=1.0,
                step=0.05,
                description="Maximum expansion size across each ring (1.0 wraps full circle).",
            ),
            ParamSchema(
                name="shell_width",
                label="Ring Thickness",
                value_type=ParamType.FLOAT,
                default=0.22,
                min_value=0.08,
                max_value=0.65,
                step=0.02,
                description="Thickness of the glowing outer rim when Hollow Ring mode is enabled.",
            ),
            ParamSchema(
                name="hollow",
                label="Hollow Bubble Ring",
                value_type=ParamType.BOOL,
                default=True,
                description="Draw bubbles as crisp hollow expanding rings (false = solid glowing orbs).",
            ),
            ParamSchema(
                name="scatter_fans",
                label="Scatter Across Fans",
                value_type=ParamType.BOOL,
                default=True,
                description="Pop bubbles independently across different fans instead of mirroring every fan.",
            ),
            ParamSchema(
                name="max_bubbles",
                label="Max Bubbles",
                value_type=ParamType.INT,
                default=10,
                min_value=1,
                max_value=24,
                step=1,
                description="Maximum concurrent expanding bubbles.",
            ),
            ParamSchema(
                name="spawn_rate",
                label="Bubble Density",
                value_type=ParamType.FLOAT,
                default=0.55,
                min_value=0.05,
                max_value=1.0,
                step=0.05,
                description="How eagerly continuous audio spawns extra bubbles above min_level.",
            ),
            ParamSchema(
                name="min_level",
                label="Min Audio Level",
                value_type=ParamType.FLOAT,
                default=0.22,
                min_value=0.0,
                max_value=0.95,
                step=0.02,
                description="Minimum band energy for continuous bubble spawning between beat hits.",
            ),
            ParamSchema(
                name="seed",
                label="Random Seed",
                value_type=ParamType.INT,
                default=None,
                nullable=True,
                description="Optional deterministic PRNG seed.",
            ),
        ),
    )

    def __init__(self, spec: LayerSpec, *, rng: random.Random | None = None) -> None:
        super().__init__(spec)
        if rng is not None and not isinstance(rng, random.Random):
            raise TypeError(f"AudioBubblesLayer rng must be random.Random or None, got {type(rng).__name__}")
        self._injected_rng: random.Random | None = rng
        self._rng: random.Random = self._make_rng()
        self._bubbles: list[_Bubble] = []
        self._spawn_accum: float = 0.0
        self._last_fan_slot: int = -1

    def _make_rng(self) -> random.Random:
        if self._injected_rng is not None:
            return self._injected_rng
        return random.Random(self._params["seed"])

    @property
    def active_bubble_count(self) -> int:
        return len(self._bubbles)

    def _on_spec_updated(self, old_spec: LayerSpec, old_params: Mapping[str, Any]) -> None:
        if self._injected_rng is None and self._params["seed"] != old_params.get("seed"):
            self._rng = random.Random(self._params["seed"])
        max_b = int(self._params["max_bubbles"])
        if len(self._bubbles) > max_b:
            self._bubbles = self._bubbles[-max_b:]

    def reset(self) -> None:
        self._bubbles.clear()
        self._spawn_accum = 0.0
        self._last_fan_slot = -1
        if self._injected_rng is None:
            self._rng = random.Random(self._params["seed"])

    def _pick_fan_slot(self, fan_count: int, scatter_fans: bool) -> int | None:
        if not scatter_fans or fan_count <= 1:
            return None
        # Avoid popping twice on the exact same fan back-to-back for lively spatial spread
        candidates = [i for i in range(fan_count) if i != self._last_fan_slot]
        slot = self._rng.choice(candidates) if candidates else 0
        self._last_fan_slot = slot
        return slot

    def _spawn_bubble(
        self,
        *,
        fan_count: int,
        scatter_fans: bool,
        expand_speed: float,
        max_radius: float,
        strength: float,
        use_secondary: bool,
        max_bubbles: int,
    ) -> None:
        base_life = 0.72 / max(0.2, expand_speed)
        jitter = self._rng.uniform(0.85, 1.18)
        lifetime = max(0.16, base_life * jitter)
        rad = max(0.2, min(1.0, max_radius * (0.65 + 0.35 * strength)))
        color = (
            self._spec.secondary_color
            if (use_secondary and self._spec.secondary_color is not None)
            else self._spec.color
        )
        if len(self._bubbles) >= max_bubbles:
            self._bubbles.pop(0)
        self._bubbles.append(
            _Bubble(
                fan_slot=self._pick_fan_slot(fan_count, scatter_fans),
                center_norm=self._rng.random(),
                age_s=0.0,
                lifetime_s=lifetime,
                max_radius=rad,
                strength=min(1.0, max(0.45, strength)),
                color=color,
            )
        )

    def render(
        self,
        dt: float,
        audio_frame: AudioFrame,
        topology: Topology,
    ) -> LayerOutput:
        delta = self._validate_render_args(dt, audio_frame, topology)
        expand_speed = float(self._params["expand_speed"])
        max_radius = float(self._params["max_radius"])
        shell_width = float(self._params["shell_width"])
        hollow = bool(self._params["hollow"])
        scatter_fans = bool(self._params["scatter_fans"])
        max_bubbles = int(self._params["max_bubbles"])
        spawn_rate = float(self._params["spawn_rate"])
        min_level = float(self._params["min_level"])

        # Advance & pop expired bubbles
        if delta > 0.0 and self._bubbles:
            alive: list[_Bubble] = []
            for b in self._bubbles:
                b.age_s += delta
                if b.age_s < b.lifetime_s:
                    alive.append(b)
            self._bubbles = alive

        rings = safe_resolve_zone_rings(topology, self._spec.zone_id)
        if not rings:
            return LayerOutput.empty()

        fan_buckets = _group_rings_by_fan(rings)
        fan_count = len(fan_buckets)

        sig = audio_frame.band(self._spec.band_id) if self._spec.band_id is not None else None
        if sig is not None:
            if sig.onset:
                strength = sig.onset_strength if sig.onset_strength > 0.0 else max(sig.level, 0.8)
                # Strong beat hits launch 1-2 crisp bubbles (using secondary_color when configured)
                burst = 2 if (scatter_fans and fan_count >= 3 and strength >= 0.65) else 1
                for idx in range(burst):
                    self._spawn_bubble(
                        fan_count=fan_count,
                        scatter_fans=scatter_fans,
                        expand_speed=expand_speed,
                        max_radius=max_radius,
                        strength=strength,
                        use_secondary=(idx == 0),
                        max_bubbles=max_bubbles,
                    )
            elif sig.level >= min_level and delta > 0.0:
                norm_above = (
                    1.0 if min_level >= 0.99 else (sig.level - min_level) / (1.0 - min_level)
                )
                # Rate scales cleanly with band energy + fan count
                per_sec = (1.5 + 7.5 * spawn_rate * norm_above) * (1.25 if scatter_fans and fan_count >= 3 else 0.75)
                self._spawn_accum += per_sec * min(delta, 0.25)
                while self._spawn_accum >= 1.0:
                    self._spawn_accum -= 1.0
                    self._spawn_bubble(
                        fan_count=fan_count,
                        scatter_fans=scatter_fans,
                        expand_speed=expand_speed,
                        max_radius=max_radius,
                        strength=min(1.0, max(0.5, sig.level)),
                        use_secondary=False,
                        max_bubbles=max_bubbles,
                    )

        if not self._bubbles:
            return LayerOutput.empty()

        pixels: dict[int, LayerPixel] = {}
        for b in self._bubbles:
            u = min(1.0, max(0.0, b.age_s / b.lifetime_s))
            # Smooth ease-out expansion + crisp pop fade near u=1.0
            curr_radius = b.max_radius * (1.0 - (1.0 - u) ** 1.6)
            fade = (1.0 - u) ** 0.85 * b.strength
            if fade <= 0.03:
                continue

            if b.fan_slot is None:
                target_rings = rings
            elif 0 <= b.fan_slot < fan_count:
                target_rings = fan_buckets[b.fan_slot]
            else:
                target_rings = fan_buckets[b.fan_slot % fan_count]

            for ring in target_rings:
                order = logical_order(ring)
                n = len(order)
                if n == 0:
                    continue
                center_idx = (b.center_norm % 1.0) * n
                half = max(1.0, n / 2.0)

                for idx, phys_led in enumerate(order):
                    d_norm = angular_distance(ring, float(idx), center_idx) / half
                    if hollow:
                        # Crisp glowing bubble shell at radius `curr_radius`
                        shell_dist = abs(d_norm - curr_radius)
                        if shell_dist <= shell_width:
                            edge = (1.0 - shell_dist / shell_width) ** 1.35
                            val = edge * fade
                            if val > 0.03:
                                merge_layer_pixel(pixels, phys_led, b.color, val)
                    else:
                        # Solid glowing bubble orb up to `curr_radius`
                        span = max(0.12, curr_radius)
                        if d_norm <= span:
                            fill = (1.0 - (d_norm / span) ** 1.5)
                            val = max(0.25, fill) * fade
                            if val > 0.03:
                                merge_layer_pixel(pixels, phys_led, b.color, val)

        return LayerOutput(pixels)
