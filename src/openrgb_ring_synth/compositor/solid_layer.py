"""Solid base color effect layer with optional brightness-only audio modulation."""

from __future__ import annotations

from openrgb_ring_synth.compositor.base import (
    EffectLayer,
    LayerOutput,
    LayerTypeInfo,
    ParamSchema,
    ParamType,
    safe_resolve_zone_leds,
)
from openrgb_ring_synth.models import AudioFrame, BlendMode, Topology


class SolidLayer(EffectLayer):
    """Locked discrete color fill across `spec.zone_id` with optional brightness modulation.

    Brightness modulation scales pixel intensity strictly without altering the
    locked base hue ratios.
    """

    layer_type = "solid"
    metadata = LayerTypeInfo(
        layer_type="solid",
        display_name="Solid Base",
        description=(
            "Fills the target zone with a locked discrete hex color. "
            "Optionally pulses brightness (never hue) with the bound audio band."
        ),
        supports_band=True,
        supports_secondary_color=False,
        default_blend_mode=BlendMode.REPLACE,
        params=(
            ParamSchema(
                name="min_brightness",
                label="Min Brightness",
                value_type=ParamType.FLOAT,
                default=0.35,
                min_value=0.0,
                max_value=1.0,
                step=0.05,
                description="Minimum brightness floor when audio_reactivity is active.",
            ),
            ParamSchema(
                name="audio_reactivity",
                label="Audio Reactivity",
                value_type=ParamType.FLOAT,
                default=0.0,
                min_value=0.0,
                max_value=1.0,
                step=0.05,
                description=(
                    "Amount of brightness modulation from the bound audio band "
                    "(0.0 = static full solid, 1.0 = full swing from min_brightness to 1.0)."
                ),
            ),
        ),
    )

    def reset(self) -> None:
        # SolidLayer is stateless; kept explicit for uniform EffectLayer lifecycle.
        return None

    def render(
        self,
        dt: float,
        audio_frame: AudioFrame,
        topology: Topology,
    ) -> LayerOutput:
        self._validate_render_args(dt, audio_frame, topology)
        leds = safe_resolve_zone_leds(topology, self._spec.zone_id)
        if not leds:
            return LayerOutput.empty()

        min_brightness: float = self._params["min_brightness"]
        reactivity: float = self._params["audio_reactivity"]

        if self._spec.band_id is None or reactivity <= 0.0:
            intensity = 1.0
        else:
            level = audio_frame.band(self._spec.band_id).level
            floor = 1.0 - reactivity * (1.0 - min_brightness)
            intensity = min(1.0, max(0.0, floor + (1.0 - floor) * level))

        return LayerOutput.from_uniform(leds, self._spec.color, intensity)
