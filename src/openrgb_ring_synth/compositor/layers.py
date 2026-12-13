"""Built-in modular effect layers facade."""

from __future__ import annotations

from openrgb_ring_synth.compositor.audio_comet_layer import AudioCometLayer
from openrgb_ring_synth.compositor.band_flash_layer import BandFlashLayer
from openrgb_ring_synth.compositor.base import EffectLayer
from openrgb_ring_synth.compositor.solid_layer import SolidLayer
from openrgb_ring_synth.compositor.sparkle_layer import SparkleLayer

BUILTIN_LAYERS: tuple[type[EffectLayer], ...] = (
    SolidLayer,
    AudioCometLayer,
    BandFlashLayer,
    SparkleLayer,
)

__all__ = [
    "AudioCometLayer",
    "BUILTIN_LAYERS",
    "BandFlashLayer",
    "SolidLayer",
    "SparkleLayer",
]
