"""openrgb-ring-synth: modular, ring-aware, audio-reactive RGB engine for OpenRGB."""

from openrgb_ring_synth.models import (
    BLACK,
    SCHEMA_VERSION,
    WHITE,
    AudioFrame,
    BandConfig,
    BandSignal,
    BlendMode,
    LayerSpec,
    Preset,
    RgbColor,
    RingZone,
    Topology,
    default_band_configs,
)

__version__ = "0.2.0b1"

__all__ = [
    "AudioFrame",
    "BLACK",
    "BandConfig",
    "BandSignal",
    "BlendMode",
    "LayerSpec",
    "Preset",
    "RgbColor",
    "RingZone",
    "SCHEMA_VERSION",
    "Topology",
    "WHITE",
    "__version__",
    "default_band_configs",
]
