"""Multi-fan Beat Relay / ping-pong energy bounce layer with zero color bleed."""

from __future__ import annotations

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
from openrgb_ring_synth.topology.geometry import logical_order


def _group_target_slots(rings: tuple[RingZone, ...]) -> list[tuple[RingZone, ...]]:
    """Group rings into sequential fan buckets (falls back to individual rings on 1-fan setups)."""
    grouped: dict[str, list[RingZone]] = {}
    order: list[str] = []
    for ring in rings:
        key = ring.group if ring.group else ring.id
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        grouped[key].append(ring)

    if len(order) >= 2:
        return [tuple(grouped[k]) for k in order]
    # Single-fan fallback: bounce between inner and outer rings so it stays kinetic.
    return [(ring,) for ring in rings]


class FanBounceLayer(EffectLayer):
    """Energy pulse bouncing fan-to-fan across the rig on audio beats or timer.

    Each fan slot remembers its locked color when struck and decays purely in
    brightness toward `#000000` over `trail_decay_ms` so trailing fans never
    muddy or drift in hue.
    """

    layer_type = "fan_bounce"
    metadata = LayerTypeInfo(
        layer_type="fan_bounce",
        display_name="Beat Relay",
        description=(
            "Bounces a crisp highlight pulse across fans (Fan 1 <-> Fan N) on "
            "each beat onset with decaying trails."
        ),
        supports_band=True,
        supports_secondary_color=True,
        default_blend_mode=BlendMode.REPLACE,
        params=(
            ParamSchema(
                name="step_on_hit",
                label="Step On Beat",
                value_type=ParamType.BOOL,
                default=True,
                description="Hop to the next fan whenever the bound audio band fires an onset.",
            ),
            ParamSchema(
                name="auto_step_s",
                label="Auto-Step Interval",
                value_type=ParamType.FLOAT,
                default=0.55,
                min_value=0.0,
                max_value=5.0,
                step=0.05,
                unit="s",
                description="Fallback time between hops when no beat hits (0.0 = beat-only).",
            ),
            ParamSchema(
                name="trail_decay_ms",
                label="Trail Fade",
                value_type=ParamType.FLOAT,
                default=420.0,
                min_value=40.0,
                max_value=2500.0,
                step=20.0,
                unit="ms",
                description="Time it takes previously lit fans to fade back down to floor.",
            ),
            ParamSchema(
                name="bounce",
                label="Ping-Pong Bounce",
                value_type=ParamType.BOOL,
                default=True,
                description="Reverse direction at the ends (Fan 1 <-> N) instead of wrapping 1 -> N -> 1.",
            ),
            ParamSchema(
                name="floor_brightness",
                label="Idle Glow",
                value_type=ParamType.FLOAT,
                default=0.0,
                min_value=0.0,
                max_value=0.5,
                step=0.02,
                description="Subtle ambient brightness kept on idle fans.",
            ),
        ),
    )

    def __init__(self, spec: LayerSpec) -> None:
        super().__init__(spec)
        self._cursor: int = 0
        self._direction: int = 1
        self._since_step_s: float = 0.0
        self._initialized: bool = False
        # slot_index -> (age_ms, peak_intensity, locked_color)
        self._slot_trails: dict[int, tuple[float, float, RgbColor]] = {}

    @property
    def current_slot(self) -> int:
        return self._cursor

    def reset(self) -> None:
        self._cursor = 0
        self._direction = 1
        self._since_step_s = 0.0
        self._initialized = False
        self._slot_trails.clear()

    def _advance(self, slot_count: int, *, bounce: bool) -> bool:
        """Advance cursor to next fan slot; returns True if an endpoint turnaround occurred."""
        if slot_count <= 1:
            self._cursor = 0
            return False
        if bounce:
            nxt = self._cursor + self._direction
            turned = False
            if nxt >= slot_count:
                self._direction = -1
                nxt = max(0, slot_count - 2)
                turned = True
            elif nxt < 0:
                self._direction = 1
                nxt = min(slot_count - 1, 1)
                turned = True
            self._cursor = nxt
            return turned
        self._cursor = (self._cursor + 1) % slot_count
        return self._cursor == 0

    def render(
        self,
        dt: float,
        audio_frame: AudioFrame,
        topology: Topology,
    ) -> LayerOutput:
        delta = self._validate_render_args(dt, audio_frame, topology)
        step_on_hit: bool = self._params["step_on_hit"]
        auto_step_s: float = self._params["auto_step_s"]
        trail_decay_ms: float = self._params["trail_decay_ms"]
        bounce: bool = self._params["bounce"]
        floor_brightness: float = self._params["floor_brightness"]

        rings = safe_resolve_zone_rings(topology, self._spec.zone_id)
        if not rings:
            return LayerOutput.empty()

        slots = _group_target_slots(rings)
        slot_count = len(slots)
        if self._cursor >= slot_count:
            self._cursor = 0

        # Age existing trails
        dt_ms = delta * 1000.0
        if dt_ms > 0.0 and self._slot_trails:
            aged: dict[int, tuple[float, float, RgbColor]] = {}
            for slot_idx, (age_ms, peak, color) in self._slot_trails.items():
                if slot_idx < slot_count:
                    new_age = age_ms + dt_ms
                    if new_age < trail_decay_ms:
                        aged[slot_idx] = (new_age, peak, color)
            self._slot_trails = aged

        self._since_step_s += delta

        sig = audio_frame.band(self._spec.band_id) if self._spec.band_id is not None else None
        hit_step = bool(step_on_hit and sig is not None and sig.onset)
        auto_step = auto_step_s > 0.0 and self._since_step_s >= auto_step_s

        if not self._initialized:
            self._initialized = True
            self._since_step_s = 0.0
            self._slot_trails[self._cursor] = (0.0, 1.0, self._spec.color)
        elif hit_step or auto_step:
            turned = self._advance(slot_count, bounce=bounce)
            self._since_step_s = 0.0
            strike_color = (
                self._spec.secondary_color
                if (self._spec.secondary_color is not None and (hit_step or turned))
                else self._spec.color
            )
            peak = 1.0
            if hit_step and sig is not None and sig.onset_strength > 0.0:
                peak = min(1.0, max(0.7, sig.onset_strength))
            self._slot_trails[self._cursor] = (0.0, peak, strike_color)

        pixels: dict[int, LayerPixel] = {}
        for slot_idx, slot_rings in enumerate(slots):
            trail = self._slot_trails.get(slot_idx)
            if trail is not None:
                age_ms, peak, locked_color = trail
                progress = min(1.0, max(0.0, age_ms / trail_decay_ms))
                intensity = max(floor_brightness, peak * ((1.0 - progress) ** 1.6))
                color = locked_color
            elif floor_brightness > 0.0:
                intensity = floor_brightness
                color = self._spec.color
            else:
                continue

            if intensity <= 0.0:
                continue
            for ring in slot_rings:
                for led_idx in logical_order(ring):
                    merge_layer_pixel(pixels, led_idx, color, intensity)

        return LayerOutput(pixels)
