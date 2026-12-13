"""Crisp 1-frame attack BandFlash effect layer with configurable hold, decay, and ring patterns."""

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
from openrgb_ring_synth.models import AudioFrame, BlendMode, LayerSpec, RingZone, Topology
from openrgb_ring_synth.topology.geometry import angular_distance, logical_order


def _select_pattern_leds(ring: RingZone, pattern: str, trigger_count: int) -> tuple[int, ...]:
    """Select physical LED indices on `ring` for the configured flash pattern."""
    order = logical_order(ring)
    n = len(order)
    if n == 0:
        return ()
    if pattern == "full":
        return order
    if pattern == "alternating":
        if n == 1:
            return order
        parity = (max(1, trigger_count) - 1) % 2
        return tuple(led for idx, led in enumerate(order) if idx % 2 == parity)
    if pattern == "dual_opposite":
        if n <= 2:
            return order
        half_span = max(0.5, n / 8.0)
        opposite_center = n / 2.0
        selected: list[int] = []
        for idx, led in enumerate(order):
            d0 = angular_distance(ring, float(idx), 0.0)
            d1 = angular_distance(ring, float(idx), opposite_center)
            if d0 < half_span or d1 < half_span:
                selected.append(led)
        return tuple(selected)
    raise ValueError(f"Unsupported BandFlash pattern {pattern!r}")


class BandFlashLayer(EffectLayer):
    """1-frame instant-attack flash layer triggered by band onsets or level crossings.

    Fades strictly in brightness toward `#000000` with zero hue drift so
    contrasting bass flashes never smear or bleed into underlying layers.
    """

    layer_type = "band_flash"
    metadata = LayerTypeInfo(
        layer_type="band_flash",
        display_name="Band Flash",
        description=(
            "Snaps instantaneously to peak intensity on a band onset or rising "
            "trigger_level crossing, holds for hold_ms, then decays monotonically to #000000."
        ),
        supports_band=True,
        supports_secondary_color=False,
        default_blend_mode=BlendMode.REPLACE,
        params=(
            ParamSchema(
                name="hold_ms",
                label="Hold Time",
                value_type=ParamType.FLOAT,
                default=25.0,
                min_value=0.0,
                max_value=2000.0,
                step=5.0,
                unit="ms",
                description="Peak intensity hold duration after trigger before decay starts.",
            ),
            ParamSchema(
                name="decay_ms",
                label="Decay Time",
                value_type=ParamType.FLOAT,
                default=160.0,
                min_value=1.0,
                max_value=5000.0,
                step=5.0,
                unit="ms",
                description="Duration of monotonic fade from peak intensity to #000000.",
            ),
            ParamSchema(
                name="decay_curve",
                label="Decay Curve",
                value_type=ParamType.FLOAT,
                default=1.8,
                min_value=1.0,
                max_value=4.0,
                step=0.1,
                description="Exponent shaping decay crispness (1.0 = linear, >1.0 = percussive).",
            ),
            ParamSchema(
                name="trigger_level",
                label="Trigger Level",
                value_type=ParamType.FLOAT,
                default=0.0,
                min_value=0.0,
                max_value=1.0,
                step=0.05,
                description=(
                    "Optional rising-edge level threshold (0.0 disables level trigger and "
                    "relies strictly on band onset=True)."
                ),
            ),
            ParamSchema(
                name="pattern",
                label="Flash Pattern",
                value_type=ParamType.ENUM,
                default="full",
                choices=("full", "dual_opposite", "alternating"),
                description="LED coverage pattern across each target ring.",
            ),
            ParamSchema(
                name="velocity_scale",
                label="Velocity Scale",
                value_type=ParamType.BOOL,
                default=False,
                description="If true, scale peak flash brightness by onset strength / band level.",
            ),
        ),
    )

    def __init__(self, spec: LayerSpec) -> None:
        super().__init__(spec)
        self._active: bool = False
        self._elapsed_ms: float = 0.0
        self._peak: float = 0.0
        self._prev_level: float = 0.0
        self._trigger_count: int = 0

    @property
    def current_intensity(self) -> float:
        """Current evaluated flash envelope intensity `[0.0, 1.0]`."""
        return self._evaluate_envelope()

    @property
    def trigger_count(self) -> int:
        """Total triggers fired since initialization or last `reset()`."""
        return self._trigger_count

    def reset(self) -> None:
        self._active = False
        self._elapsed_ms = 0.0
        self._peak = 0.0
        self._prev_level = 0.0
        self._trigger_count = 0

    def _evaluate_envelope(self) -> float:
        if not self._active or self._peak <= 0.0:
            return 0.0
        hold_ms: float = self._params["hold_ms"]
        decay_ms: float = self._params["decay_ms"]
        decay_curve: float = self._params["decay_curve"]

        if self._elapsed_ms <= hold_ms:
            return self._peak
        decay_elapsed = self._elapsed_ms - hold_ms
        if decay_elapsed >= decay_ms:
            return 0.0
        progress = decay_elapsed / decay_ms
        return self._peak * ((1.0 - progress) ** decay_curve)

    def render(
        self,
        dt: float,
        audio_frame: AudioFrame,
        topology: Topology,
    ) -> LayerOutput:
        delta = self._validate_render_args(dt, audio_frame, topology)
        hold_ms: float = self._params["hold_ms"]
        decay_ms: float = self._params["decay_ms"]
        trigger_level: float = self._params["trigger_level"]
        pattern: str = self._params["pattern"]
        velocity_scale: bool = self._params["velocity_scale"]

        signal = audio_frame.band(self._spec.band_id) if self._spec.band_id is not None else None
        triggered = False
        if signal is not None:
            onset_hit = signal.onset
            level_cross = trigger_level > 0.0 and self._prev_level < trigger_level <= signal.level
            triggered = onset_hit or level_cross
            self._prev_level = signal.level

        if triggered and signal is not None:
            self._active = True
            self._elapsed_ms = 0.0
            if velocity_scale:
                strength = signal.onset_strength if signal.onset_strength > 0.0 else signal.level
                self._peak = min(1.0, max(0.35, strength))
            else:
                self._peak = 1.0
            self._trigger_count += 1
        elif self._active:
            self._elapsed_ms += delta * 1000.0
            if self._elapsed_ms >= hold_ms + decay_ms:
                self._active = False
                self._peak = 0.0

        intensity = self._evaluate_envelope()
        if intensity <= 0.0:
            return LayerOutput.empty()

        rings = safe_resolve_zone_rings(topology, self._spec.zone_id)
        if not rings:
            return LayerOutput.empty()

        pixels: dict[int, LayerPixel] = {}
        for ring in rings:
            for led_idx in _select_pattern_leds(ring, pattern, self._trigger_count):
                merge_layer_pixel(pixels, led_idx, self._spec.color, intensity)

        return LayerOutput(pixels)
