"""Modular pluggable effect layers, zero-bleed compositor, and atomic preset store."""

from openrgb_ring_synth.compositor.audio_bubbles_layer import AudioBubblesLayer
from openrgb_ring_synth.compositor.audio_comet_layer import AudioCometLayer
from openrgb_ring_synth.compositor.band_flash_layer import BandFlashLayer
from openrgb_ring_synth.compositor.base import (
    EffectLayer,
    LayerOutput,
    LayerPixel,
    LayerTypeInfo,
    ParamSchema,
    ParamType,
    merge_layer_pixel,
)
from openrgb_ring_synth.compositor.engine import (
    CompositedFrame,
    ZeroBleedCompositor,
    apply_intensity_and_gamma,
)
from openrgb_ring_synth.compositor.fan_bounce_layer import FanBounceLayer
from openrgb_ring_synth.compositor.fan_wave_layer import FanWaveLayer
from openrgb_ring_synth.compositor.layers import BUILTIN_LAYERS
from openrgb_ring_synth.compositor.presets import (
    PresetStore,
    check_preset_topology,
    load_preset_file,
    save_preset_file,
    validate_preset_id,
)
from openrgb_ring_synth.compositor.radial_ripple_layer import RadialRippleLayer
from openrgb_ring_synth.compositor.registry import LayerRegistry, create_default_registry
from openrgb_ring_synth.compositor.solid_layer import SolidLayer
from openrgb_ring_synth.compositor.sparkle_layer import SparkleLayer
from openrgb_ring_synth.compositor.vu_arc_layer import VuArcLayer

__all__ = [
    "AudioBubblesLayer",
    "AudioCometLayer",
    "BUILTIN_LAYERS",
    "BandFlashLayer",
    "CompositedFrame",
    "EffectLayer",
    "FanBounceLayer",
    "FanWaveLayer",
    "LayerOutput",
    "LayerPixel",
    "LayerRegistry",
    "LayerTypeInfo",
    "ParamSchema",
    "ParamType",
    "PresetStore",
    "RadialRippleLayer",
    "SolidLayer",
    "SparkleLayer",
    "VuArcLayer",
    "ZeroBleedCompositor",
    "apply_intensity_and_gamma",
    "check_preset_topology",
    "create_default_registry",
    "load_preset_file",
    "merge_layer_pixel",
    "save_preset_file",
    "validate_preset_id",
]
