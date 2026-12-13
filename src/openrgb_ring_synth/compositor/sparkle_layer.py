"""Crisp single-LED Sparkle accent effect layer with deterministic RNG seeding."""

from __future__ import annotations

from collections.abc import Mapping
import random
from typing import Any

from openrgb_ring_synth.compositor.base import (
    EffectLayer,
    LayerOutput,
    LayerPixel,
    LayerTypeInfo,
    ParamSchema,
    ParamType,
    safe_resolve_zone_leds,
)
from openrgb_ring_synth.models import AudioFrame, BlendMode, LayerSpec, Topology


class SparkleLayer(EffectLayer):
    """Single-LED sparkle accent pops driven by high-frequency band energy/onsets.

    Supports both a schema `seed` parameter and an optional injected
    `random.Random` instance for deterministic testing.
    """

    layer_type = "sparkle"
    metadata = LayerTypeInfo(
        layer_type="sparkle",
        display_name="Sparkle Accents",
        description=(
            "Triggers crisp single-LED accent pops across the target zone on "
            "bound band onsets or sustained energy above min_level."
        ),
        supports_band=True,
        supports_secondary_color=False,
        default_blend_mode=BlendMode.REPLACE,
        params=(
            ParamSchema(
                name="density",
                label="Sparkle Density",
                value_type=ParamType.FLOAT,
                default=0.35,
                min_value=0.0,
                max_value=1.0,
                step=0.05,
                description="Fraction of zone LEDs sparked on strong hits and shimmer rate scaling.",
            ),
            ParamSchema(
                name="decay_ms",
                label="Sparkle Decay",
                value_type=ParamType.FLOAT,
                default=95.0,
                min_value=5.0,
                max_value=2000.0,
                step=5.0,
                unit="ms",
                description="Fade-to-black lifetime of each single-LED sparkle.",
            ),
            ParamSchema(
                name="min_level",
                label="Min Trigger Level",
                value_type=ParamType.FLOAT,
                default=0.15,
                min_value=0.0,
                max_value=1.0,
                step=0.05,
                description="Minimum band level required before continuous shimmer sparkles spawn.",
            ),
            ParamSchema(
                name="seed",
                label="Random Seed",
                value_type=ParamType.INT,
                default=None,
                nullable=True,
                description="Optional deterministic PRNG seed (null = non-deterministic system seed).",
            ),
        ),
    )

    def __init__(self, spec: LayerSpec, *, rng: random.Random | None = None) -> None:
        super().__init__(spec)
        if rng is not None and not isinstance(rng, random.Random):
            raise TypeError(f"SparkleLayer rng must be random.Random or None, got {type(rng).__name__}")
        self._injected_rng: random.Random | None = rng
        self._rng: random.Random = self._make_rng()
        self._sparks: dict[int, tuple[float, float]] = {}

    def _make_rng(self) -> random.Random:
        if self._injected_rng is not None:
            return self._injected_rng
        seed: int | None = self._params["seed"]
        return random.Random(seed)

    @property
    def active_spark_count(self) -> int:
        """Number of currently glowing single-LED sparkles."""
        return len(self._sparks)

    def _on_spec_updated(self, old_spec: LayerSpec, old_params: Mapping[str, Any]) -> None:
        if self._injected_rng is None and self._params["seed"] != old_params.get("seed"):
            self._rng = random.Random(self._params["seed"])

    def reset(self) -> None:
        self._sparks.clear()
        if self._injected_rng is None:
            self._rng = random.Random(self._params["seed"])

    def _spawn_leds(self, leds: tuple[int, ...], count: int, peak: float) -> None:
        if count <= 0 or not leds:
            return
        capped = min(count, len(leds))
        inactive = [led for led in leds if led not in self._sparks]
        if len(inactive) >= capped:
            chosen = self._rng.sample(inactive, capped)
        else:
            chosen = list(inactive)
            needed = capped - len(chosen)
            active_pool = [led for led in leds if led in self._sparks]
            if needed > 0 and active_pool:
                chosen.extend(self._rng.sample(active_pool, min(needed, len(active_pool))))
        for led in chosen:
            self._sparks[led] = (0.0, peak)

    def render(
        self,
        dt: float,
        audio_frame: AudioFrame,
        topology: Topology,
    ) -> LayerOutput:
        delta = self._validate_render_args(dt, audio_frame, topology)
        density: float = self._params["density"]
        decay_ms: float = self._params["decay_ms"]
        min_level: float = self._params["min_level"]

        elapsed_ms = delta * 1000.0
        if elapsed_ms > 0.0 and self._sparks:
            updated: dict[int, tuple[float, float]] = {}
            for led_idx, (age_ms, peak) in self._sparks.items():
                new_age = age_ms + elapsed_ms
                if new_age < decay_ms:
                    updated[led_idx] = (new_age, peak)
            self._sparks = updated

        leds = safe_resolve_zone_leds(topology, self._spec.zone_id)
        if not leds:
            return LayerOutput.empty()

        led_set = set(leds)
        if self._sparks:
            self._sparks = {idx: val for idx, val in self._sparks.items() if idx in led_set}

        signal = audio_frame.band(self._spec.band_id) if self._spec.band_id is not None else None
        if signal is not None and density > 0.0:
            if signal.onset:
                strength = signal.onset_strength if signal.onset_strength > 0.0 else max(signal.level, 0.75)
                burst_count = max(1, int(round(len(leds) * density * max(0.35, strength))))
                self._spawn_leds(leds, burst_count, peak=1.0)
            elif signal.level >= min_level and delta > 0.0:
                norm_above = (
                    1.0
                    if min_level >= 1.0
                    else (signal.level - min_level) / (1.0 - min_level)
                )
                drive = 0.2 + 0.8 * norm_above
                expected = len(leds) * density * drive * min(delta, 0.25) * 12.0
                whole = int(expected)
                frac = expected - whole
                count = whole + (1 if self._rng.random() < frac else 0)
                if count > 0:
                    self._spawn_leds(leds, count, peak=min(1.0, max(0.45, signal.level)))

        if not self._sparks:
            return LayerOutput.empty()

        pixels: dict[int, LayerPixel] = {}
        for led_idx, (age_ms, peak) in self._sparks.items():
            progress = min(1.0, max(0.0, age_ms / decay_ms))
            intensity = peak * ((1.0 - progress) ** 2.0)
            if intensity > 0.0:
                pixels[led_idx] = LayerPixel(color=self._spec.color, intensity=intensity)

        return LayerOutput(pixels)
