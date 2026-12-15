"""Built-in modular effect layers facade."""

from __future__ import annotations

from openrgb_ring_synth.compositor.audio_bubbles_layer import AudioBubblesLayer
from openrgb_ring_synth.compositor.audio_comet_layer import AudioCometLayer
from openrgb_ring_synth.compositor.band_flash_layer import BandFlashLayer
from openrgb_ring_synth.compositor.base import EffectLayer
from openrgb_ring_synth.compositor.fan_bounce_layer import FanBounceLayer
from openrgb_ring_synth.compositor.fan_wave_layer import FanWaveLayer
from openrgb_ring_synth.compositor.radial_ripple_layer import RadialRippleLayer
from openrgb_ring_synth.compositor.solid_layer import SolidLayer
from openrgb_ring_synth.compositor.sparkle_layer import SparkleLayer
from openrgb_ring_synth.compositor.vu_arc_layer import VuArcLayer

BUILTIN_LAYERS: tuple[type[EffectLayer], ...] = (
    SolidLayer,
    AudioCometLayer,
    BandFlashLayer,
    SparkleLayer,
    VuArcLayer,
    FanWaveLayer,
    FanBounceLayer,
    RadialRippleLayer,
    AudioBubblesLayer,
)

__all__ = [
    "AudioBubblesLayer",
    "AudioCometLayer",
    "BUILTIN_LAYERS",
    "BandFlashLayer",
    "FanBounceLayer",
    "FanWaveLayer",
    "RadialRippleLayer",
    "SolidLayer",
    "SparkleLayer",
    "VuArcLayer",
]
