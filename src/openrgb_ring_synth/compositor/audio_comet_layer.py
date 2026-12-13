"""Ring-aware circular AudioComet effect layer with seamless wrap-around and audio dynamics."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import math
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
from openrgb_ring_synth.topology.geometry import (
    angular_distance,
    logical_order,
    trailing_distance,
)

_TAIL_EXP_K = 3.5
_EXP_NEG_K = math.exp(-_TAIL_EXP_K)
_ONE_MINUS_EXP_NEG_K = 1.0 - _EXP_NEG_K


@dataclass
class _SpawnedComet:
    phase: float
    direction: int
    speed: float
    distance_traveled: float
    max_distance: float
    strength: float


def _sample_comet_intensity(
    dist_behind: float,
    dist_short: float,
    *,
    tail_leds: float,
    head_width: float,
) -> float:
    """Evaluate normalized `[0.0, 1.0]` comet head + exponential tail brightness."""
    leading_span = min(1.0, head_width)
    head_plateau = max(0.0, head_width - 1.0)

    leading_val = 0.0
    if dist_short < dist_behind and dist_short < leading_span:
        leading_val = 1.0 - (dist_short / leading_span)

    tail_val = 0.0
    if dist_behind <= tail_leds:
        if dist_behind <= head_plateau:
            tail_val = 1.0
        else:
            span = max(tail_leds - head_plateau, 1e-6)
            u = min(1.0, max(0.0, (dist_behind - head_plateau) / span))
            tail_val = max(0.0, (math.exp(-_TAIL_EXP_K * u) - _EXP_NEG_K) / _ONE_MINUS_EXP_NEG_K)

    return max(leading_val, tail_val)


class AudioCometLayer(EffectLayer):
    """Ring-aware circular orbiting comet with onset spawns, speed kick, tail punch, and flip.

    Uses `topology/geometry.py` (`resolve_zone_rings`, `logical_order`,
    `trailing_distance`, `angular_distance`) so comets wrap seamlessly across
    each ring's `0 <-> N-1` seam in both clockwise (`+1`) and counter-clockwise
    (`-1`) directions while decaying purely in brightness toward `#000000`.
    """

    layer_type = "audio_comet"
    metadata = LayerTypeInfo(
        layer_type="audio_comet",
        display_name="Audio Comet",
        description=(
            "Circular ring-aware orbiting comet with exponential fade-to-black tail, "
            "optional onset-spawned comets, speed kick/drag, tail punch, and hit reversal."
        ),
        supports_band=True,
        supports_secondary_color=True,
        default_blend_mode=BlendMode.REPLACE,
        params=(
            ParamSchema(
                name="base_speed",
                label="Base Speed",
                value_type=ParamType.FLOAT,
                default=0.35,
                min_value=0.0,
                max_value=10.0,
                step=0.05,
                unit="rev/s",
                description="Steady orbital speed in revolutions/sec (0.0 allows spawn-only comets).",
            ),
            ParamSchema(
                name="direction",
                label="Direction",
                value_type=ParamType.ENUM,
                default=1,
                choices=(-1, 1),
                description="Orbit direction: 1 = clockwise, -1 = counter-clockwise.",
            ),
            ParamSchema(
                name="comet_count",
                label="Comet Count",
                value_type=ParamType.INT,
                default=1,
                min_value=0,
                max_value=8,
                step=1,
                description="Number of evenly spaced base orbiting comets (0 = onset-spawned only).",
            ),
            ParamSchema(
                name="tail_length",
                label="Tail Length",
                value_type=ParamType.FLOAT,
                default=0.45,
                min_value=0.05,
                max_value=0.95,
                step=0.05,
                unit="fraction",
                description="Fraction of the ring covered by the exponential fade-to-black tail.",
            ),
            ParamSchema(
                name="head_width",
                label="Head Width",
                value_type=ParamType.FLOAT,
                default=1.0,
                min_value=0.25,
                max_value=4.0,
                step=0.25,
                unit="LEDs",
                description="Width of the bright comet head in LED units.",
            ),
            ParamSchema(
                name="spawn_on_hit",
                label="Spawn On Hit",
                value_type=ParamType.BOOL,
                default=False,
                description="Launch a fresh transient comet on every bound band onset.",
            ),
            ParamSchema(
                name="max_spawned",
                label="Max Spawned",
                value_type=ParamType.INT,
                default=4,
                min_value=0,
                max_value=16,
                step=1,
                description="Maximum concurrent onset-spawned comets.",
            ),
            ParamSchema(
                name="spawn_speed",
                label="Spawn Speed",
                value_type=ParamType.FLOAT,
                default=1.25,
                min_value=0.05,
                max_value=10.0,
                step=0.05,
                unit="rev/s",
                description="Orbital speed of onset-spawned comets in revolutions/sec.",
            ),
            ParamSchema(
                name="spawn_revolutions",
                label="Spawn Revolutions",
                value_type=ParamType.FLOAT,
                default=1.0,
                min_value=0.25,
                max_value=4.0,
                step=0.25,
                unit="revs",
                description="Number of revolutions each onset-spawned comet travels before expiring.",
            ),
            ParamSchema(
                name="speed_kick",
                label="Speed Kick",
                value_type=ParamType.FLOAT,
                default=0.0,
                min_value=0.0,
                max_value=10.0,
                step=0.05,
                unit="rev/s",
                description="Velocity surge added on bound band onset/energy.",
            ),
            ParamSchema(
                name="speed_drag",
                label="Speed Drag",
                value_type=ParamType.FLOAT,
                default=4.0,
                min_value=0.1,
                max_value=20.0,
                step=0.1,
                unit="1/s",
                description="Exponential decay rate returning speed boost and punch back to baseline.",
            ),
            ParamSchema(
                name="tail_punch",
                label="Tail Punch",
                value_type=ParamType.FLOAT,
                default=0.0,
                min_value=0.0,
                max_value=2.0,
                step=0.05,
                description="Temporary tail extension and brightness punch driven by bound band energy.",
            ),
            ParamSchema(
                name="flip_on_hit",
                label="Flip On Hit",
                value_type=ParamType.BOOL,
                default=False,
                description="Reverse orbital direction on every bound band onset.",
            ),
        ),
    )

    def __init__(self, spec: LayerSpec) -> None:
        super().__init__(spec)
        self._base_phase: float = 0.0
        self._direction_sign: int = int(self._params["direction"])
        self._speed_boost: float = 0.0
        self._punch_env: float = 0.0
        self._spawned: list[_SpawnedComet] = []

    @property
    def base_phase(self) -> float:
        """Current normalized orbital phase `[0.0, 1.0)` of base comet 0."""
        return self._base_phase

    @property
    def direction_sign(self) -> int:
        """Current active orbit direction (`+1` CW or `-1` CCW)."""
        return self._direction_sign

    @property
    def speed_boost(self) -> float:
        """Current decaying velocity surge in revolutions/sec."""
        return self._speed_boost

    @property
    def effective_speed(self) -> float:
        """Current total base comet speed (`base_speed + speed_boost`) in rev/s."""
        return float(self._params["base_speed"]) + self._speed_boost

    @property
    def punch_envelope(self) -> float:
        """Current normalized `[0.0, 1.0]` tail punch envelope."""
        return self._punch_env

    @property
    def active_spawned_count(self) -> int:
        """Number of currently active onset-spawned transient comets."""
        return len(self._spawned)

    def _on_spec_updated(self, old_spec: LayerSpec, old_params: Mapping[str, Any]) -> None:
        if self._params["direction"] != old_params.get("direction"):
            self._direction_sign = int(self._params["direction"])
        max_spawned = int(self._params["max_spawned"])
        if len(self._spawned) > max_spawned:
            self._spawned = self._spawned[-max_spawned:] if max_spawned > 0 else []

    def reset(self) -> None:
        self._base_phase = 0.0
        self._direction_sign = int(self._params["direction"])
        self._speed_boost = 0.0
        self._punch_env = 0.0
        self._spawned.clear()

    def _render_comet_on_ring(
        self,
        pixels: dict[int, LayerPixel],
        ring: RingZone,
        *,
        phase: float,
        direction: int,
        color: RgbColor,
        tail_fraction: float,
        head_width: float,
        amplitude: float,
        punch_boost: float,
    ) -> None:
        order = logical_order(ring)
        n = len(order)
        if n == 0 or amplitude <= 0.0:
            return

        if ring.is_ring:
            head_pos = (phase % 1.0) * n
        else:
            head_pos = max(0.0, min(1.0, phase)) * (n - 1) if n > 1 else 0.0

        tail_leds = max(1.0, tail_fraction * n)

        for logical_idx, physical_led in enumerate(order):
            dist_behind = trailing_distance(ring, float(logical_idx), head_pos, direction=direction)
            dist_short = angular_distance(ring, float(logical_idx), head_pos)
            raw = _sample_comet_intensity(
                dist_behind,
                dist_short,
                tail_leds=tail_leds,
                head_width=head_width,
            )
            if raw <= 0.0:
                continue
            boosted = min(1.0, raw * (1.0 + punch_boost)) * amplitude
            if boosted > 0.0:
                merge_layer_pixel(pixels, physical_led, color, boosted)

    def render(
        self,
        dt: float,
        audio_frame: AudioFrame,
        topology: Topology,
    ) -> LayerOutput:
        delta = self._validate_render_args(dt, audio_frame, topology)

        base_speed: float = self._params["base_speed"]
        comet_count: int = self._params["comet_count"]
        tail_length: float = self._params["tail_length"]
        head_width: float = self._params["head_width"]
        spawn_on_hit: bool = self._params["spawn_on_hit"]
        max_spawned: int = self._params["max_spawned"]
        spawn_speed: float = self._params["spawn_speed"]
        spawn_revolutions: float = self._params["spawn_revolutions"]
        speed_kick: float = self._params["speed_kick"]
        speed_drag: float = self._params["speed_drag"]
        tail_punch: float = self._params["tail_punch"]
        flip_on_hit: bool = self._params["flip_on_hit"]

        decay_factor = math.exp(-speed_drag * delta) if delta > 0.0 else 1.0
        self._speed_boost *= decay_factor
        if self._speed_boost < 1e-6:
            self._speed_boost = 0.0
        self._punch_env *= decay_factor
        if self._punch_env < 1e-6:
            self._punch_env = 0.0

        signal = audio_frame.band(self._spec.band_id) if self._spec.band_id is not None else None
        if signal is not None:
            if signal.onset:
                strength = signal.onset_strength if signal.onset_strength > 0.0 else max(signal.level, 1.0)
                if flip_on_hit:
                    self._direction_sign = -self._direction_sign
                if speed_kick > 0.0:
                    self._speed_boost = min(speed_kick * 1.5, self._speed_boost + speed_kick * strength)
                if tail_punch > 0.0:
                    self._punch_env = min(1.0, max(self._punch_env, strength))
                if spawn_on_hit and max_spawned > 0:
                    if len(self._spawned) >= max_spawned:
                        self._spawned.pop(0)
                    self._spawned.append(
                        _SpawnedComet(
                            phase=0.0,
                            direction=self._direction_sign,
                            speed=spawn_speed,
                            distance_traveled=0.0,
                            max_distance=spawn_revolutions,
                            strength=min(1.0, max(0.35, strength)),
                        )
                    )
            else:
                if speed_kick > 0.0 and signal.level > 0.0:
                    self._speed_boost = max(self._speed_boost, speed_kick * 0.25 * signal.level)
                if tail_punch > 0.0 and signal.level > 0.0:
                    self._punch_env = max(self._punch_env, signal.level)

        if delta > 0.0:
            total_speed = base_speed + self._speed_boost
            self._base_phase = (self._base_phase + self._direction_sign * total_speed * delta) % 1.0

            remaining: list[_SpawnedComet] = []
            for comet in self._spawned:
                step_rev = (comet.speed + self._speed_boost * 0.5) * delta
                comet.phase = (comet.phase + comet.direction * step_rev) % 1.0
                comet.distance_traveled += step_rev
                if comet.distance_traveled < comet.max_distance:
                    remaining.append(comet)
            self._spawned = remaining

        rings = safe_resolve_zone_rings(topology, self._spec.zone_id)
        if not rings or (comet_count == 0 and not self._spawned):
            return LayerOutput.empty()

        punch_boost = tail_punch * self._punch_env
        effective_tail_fraction = min(0.95, tail_length * (1.0 + 0.5 * punch_boost))
        spawn_color = self._spec.secondary_color or self._spec.color

        pixels: dict[int, LayerPixel] = {}
        for ring in rings:
            for idx in range(comet_count):
                offset_phase = (self._base_phase + idx / float(comet_count)) % 1.0
                self._render_comet_on_ring(
                    pixels,
                    ring,
                    phase=offset_phase,
                    direction=self._direction_sign,
                    color=self._spec.color,
                    tail_fraction=effective_tail_fraction,
                    head_width=head_width,
                    amplitude=1.0,
                    punch_boost=punch_boost,
                )

            for comet in self._spawned:
                life_ratio = comet.distance_traveled / max(comet.max_distance, 1e-6)
                fade = 1.0 if life_ratio <= 0.85 else max(0.0, (1.0 - life_ratio) / 0.15)
                self._render_comet_on_ring(
                    pixels,
                    ring,
                    phase=comet.phase,
                    direction=comet.direction,
                    color=spawn_color,
                    tail_fraction=effective_tail_fraction,
                    head_width=head_width,
                    amplitude=comet.strength * fade,
                    punch_boost=punch_boost,
                )

        return LayerOutput(pixels)
