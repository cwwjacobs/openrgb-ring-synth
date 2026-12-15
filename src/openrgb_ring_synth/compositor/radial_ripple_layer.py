"""Center-outward radial ripple ("Center Drop") effect layer for dual-ring Halo2 fans."""

from __future__ import annotations

from dataclasses import dataclass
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


@dataclass
class _Ripple:
    age_s: float
    strength: float
    origin_norm: float


def _split_fan_rings(
    rings: tuple[RingZone, ...],
) -> list[tuple[list[RingZone], list[RingZone]]]:
    """Group rings per fan into `(inner_hub_rings, outer_halo_rings)` pairs."""
    by_group: dict[str, list[RingZone]] = {}
    order: list[str] = []
    for ring in rings:
        key = ring.group if ring.group else ring.id
        if key not in by_group:
            by_group[key] = []
            order.append(key)
        by_group[key].append(ring)

    pairs: list[tuple[list[RingZone], list[RingZone]]] = []
    for key in order:
        grp = by_group[key]
        if len(grp) == 1:
            pairs.append(([], grp))
            continue
        inner = [r for r in grp if r.id == "inner_ring" or r.id.endswith("_inner")]
        outer = [r for r in grp if r.id == "outer_ring" or r.id.endswith("_outer")]
        if inner and outer:
            pairs.append((inner, outer))
        else:
            ordered = sorted(grp, key=lambda r: len(r.led_indices))
            pairs.append(([ordered[0]], ordered[1:]))
    return pairs


class RadialRippleLayer(EffectLayer):
    """Center-outward sound drop propagating from inner hub to outer halo over lower layers.

    On a beat onset, lights the inner hub first (`spec.secondary_color` if set,
    otherwise `spec.color`), then launches a sparse expanding shockwave across the
    outer halo (`spec.color`). Every untouched LED stays transparent in `LayerOutput`
    so continuous lower layers (like a Sub-Bass bed) remain alive underneath with
    zero hue bleed.
    """

    layer_type = "radial_ripple"
    metadata = LayerTypeInfo(
        layer_type="radial_ripple",
        display_name="Center Drop",
        description=(
            "Drops sound energy into the center hub and ripples outward across the "
            "outer halo, flowing cleanly over lower layers without shutting them off."
        ),
        supports_band=True,
        supports_secondary_color=True,
        default_blend_mode=BlendMode.REPLACE,
        params=(
            ParamSchema(
                name="duration_ms",
                label="Ripple Duration",
                value_type=ParamType.FLOAT,
                default=420.0,
                min_value=120.0,
                max_value=2000.0,
                step=10.0,
                unit="ms",
                description="Total time for a center drop to expand through the outer halo and fade.",
            ),
            ParamSchema(
                name="hub_ratio",
                label="Center Hub Phase",
                value_type=ParamType.FLOAT,
                default=0.30,
                min_value=0.15,
                max_value=0.65,
                step=0.05,
                description="Fraction of the drop spent illuminating the center hub before handing off.",
            ),
            ParamSchema(
                name="wave_width",
                label="Wave Width",
                value_type=ParamType.FLOAT,
                default=0.28,
                min_value=0.10,
                max_value=0.75,
                step=0.02,
                description="Crispness of the traveling shockwave crest (narrower reveals more base underneath).",
            ),
            ParamSchema(
                name="spread_mode",
                label="Ripple Style",
                value_type=ParamType.ENUM,
                default="dual_wave",
                choices=("dual_wave", "ring_pulse", "spiral_out"),
                description="How the ripple travels around the outer halo after leaving the center hub.",
            ),
            ParamSchema(
                name="max_ripples",
                label="Max Overlapping Drops",
                value_type=ParamType.INT,
                default=4,
                min_value=1,
                max_value=8,
                step=1,
                description="Maximum concurrent ripples allowed for rapid back-to-back beats.",
            ),
            ParamSchema(
                name="rotate_origin",
                label="Rotate Impact Angle",
                value_type=ParamType.BOOL,
                default=True,
                description="Shift each new drop's entry angle slightly around the ring for organic motion.",
            ),
            ParamSchema(
                name="level_trigger",
                label="Level Trigger",
                value_type=ParamType.FLOAT,
                default=0.0,
                min_value=0.0,
                max_value=1.0,
                step=0.05,
                description="Optional rising-edge level threshold (0.0 uses beat onsets only).",
            ),
        ),
    )

    def __init__(self, spec: LayerSpec) -> None:
        super().__init__(spec)
        self._ripples: list[_Ripple] = []
        self._origin_cursor: float = 0.0
        self._prev_level: float = 0.0

    @property
    def active_ripple_count(self) -> int:
        return len(self._ripples)

    def reset(self) -> None:
        self._ripples.clear()
        self._origin_cursor = 0.0
        self._prev_level = 0.0

    def render(
        self,
        dt: float,
        audio_frame: AudioFrame,
        topology: Topology,
    ) -> LayerOutput:
        delta = self._validate_render_args(dt, audio_frame, topology)
        duration_s = float(self._params["duration_ms"]) / 1000.0
        hub_ratio = float(self._params["hub_ratio"])
        wave_width = float(self._params["wave_width"])
        spread_mode = str(self._params["spread_mode"])
        max_ripples = int(self._params["max_ripples"])
        rotate_origin = bool(self._params["rotate_origin"])
        level_trigger = float(self._params["level_trigger"])

        # Advance & prune expired ripples
        if delta > 0.0 and self._ripples:
            alive: list[_Ripple] = []
            for rip in self._ripples:
                rip.age_s += delta
                if rip.age_s < duration_s:
                    alive.append(rip)
            self._ripples = alive

        # Spawn new center drop on onset or rising level crossing
        sig = audio_frame.band(self._spec.band_id) if self._spec.band_id is not None else None
        if sig is not None:
            level_cross = level_trigger > 0.0 and self._prev_level < level_trigger <= sig.level
            self._prev_level = sig.level
            if sig.onset or level_cross:
                strength = sig.onset_strength if sig.onset_strength > 0.0 else max(sig.level, 0.75)
                strength = min(1.0, max(0.55, strength))
                origin = self._origin_cursor if rotate_origin else 0.0
                if rotate_origin:
                    # Golden-ratio angle advance keeps consecutive drops balanced around the circle
                    self._origin_cursor = (self._origin_cursor + 0.381966) % 1.0
                if len(self._ripples) >= max_ripples:
                    self._ripples.pop(0)
                self._ripples.append(_Ripple(age_s=0.0, strength=strength, origin_norm=origin))

        if not self._ripples:
            return LayerOutput.empty()

        rings = safe_resolve_zone_rings(topology, self._spec.zone_id)
        if not rings:
            return LayerOutput.empty()

        fan_pairs = _split_fan_rings(rings)
        wave_color = self._spec.color
        hub_color = self._spec.secondary_color or wave_color
        pixels: dict[int, LayerPixel] = {}

        outer_start = hub_ratio * 0.55
        outer_span = max(0.15, 1.0 - outer_start)

        for rip in self._ripples:
            progress = min(1.0, max(0.0, rip.age_s / duration_s))

            # Phase 1: Center hub impact (quick strike, smooth handoff back to base layer)
            hub_env = 0.0
            if progress <= hub_ratio:
                u_hub = progress / max(hub_ratio, 1e-6)
                # Fast snap at impact, smooth cosine taper as energy leaves the hub
                hub_env = math.cos(u_hub * math.pi * 0.5) ** 1.15 * rip.strength

            # Phase 2: Outward halo propagation
            outer_u = (progress - outer_start) / outer_span if progress >= outer_start else -1.0

            for inner_rings, outer_rings in fan_pairs:
                if hub_env > 0.03:
                    for ring in inner_rings:
                        order = logical_order(ring)
                        n = len(order)
                        if n == 0:
                            continue
                        origin_idx = (rip.origin_norm % 1.0) * n
                        half = max(1.0, n / 2.0)
                        for idx, phys_led in enumerate(order):
                            # Slight center-burst sweep around hub for liquid feel
                            d_norm = angular_distance(ring, float(idx), origin_idx) / half
                            u_hub = progress / max(hub_ratio, 1e-6)
                            reach = min(1.0, u_hub * 2.2)
                            if d_norm <= reach + 0.25:
                                local = max(0.0, 1.0 - max(0.0, d_norm - reach) / 0.25)
                                merge_layer_pixel(pixels, phys_led, hub_color, hub_env * local)

                if 0.0 <= outer_u < 1.0:
                    # Overall fade as the outer shockwave dissipates at the far side
                    fade = (1.0 - outer_u) ** 0.75 * rip.strength
                    for ring in outer_rings:
                        order = logical_order(ring)
                        n = len(order)
                        if n == 0:
                            continue
                        origin_idx = (rip.origin_norm % 1.0) * n

                        if spread_mode == "ring_pulse":
                            pulse = math.sin(outer_u * math.pi) * rip.strength
                            if pulse > 0.03:
                                for phys_led in order:
                                    merge_layer_pixel(pixels, phys_led, wave_color, pulse)
                            continue

                        if spread_mode == "spiral_out":
                            head_norm = outer_u
                            for idx, phys_led in enumerate(order):
                                pos_norm = ((idx - origin_idx) % n) / float(n)
                                behind = (head_norm - pos_norm) % 1.0
                                if behind <= wave_width:
                                    crest = (1.0 - behind / wave_width) ** 1.5
                                    val = crest * fade
                                    if val > 0.03:
                                        merge_layer_pixel(pixels, phys_led, wave_color, val)
                            continue

                        # Default: dual_wave — twin expanding crests sweeping symmetrically around outer ring
                        half = max(1.0, n / 2.0)
                        crest_pos = outer_u * (1.0 + wave_width * 0.5)
                        for idx, phys_led in enumerate(order):
                            d_norm = angular_distance(ring, float(idx), origin_idx) / half
                            delta_pos = crest_pos - d_norm
                            if -0.08 <= delta_pos <= wave_width:
                                if delta_pos < 0.0:
                                    shape = 1.0 + delta_pos / 0.08
                                else:
                                    shape = (1.0 - delta_pos / wave_width) ** 1.4
                                val = shape * fade
                                if val > 0.03:
                                    merge_layer_pixel(pixels, phys_led, wave_color, val)

        return LayerOutput(pixels)
