"""Deterministic unit tests for the pluggable layer architecture and built-in effect layers."""

from __future__ import annotations

import math
import random

import pytest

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
from openrgb_ring_synth.compositor.registry import LayerRegistry, create_default_registry
from openrgb_ring_synth.compositor.solid_layer import SolidLayer
from openrgb_ring_synth.compositor.sparkle_layer import SparkleLayer
from openrgb_ring_synth.models import (
    AudioFrame,
    BandSignal,
    BlendMode,
    LayerSpec,
    RgbColor,
    RingZone,
    Topology,
)
from openrgb_ring_synth.topology.geometry import logical_order
from openrgb_ring_synth.topology.store import create_default_halo2_topology

BLUE_ICE = RgbColor.from_hex("#38A6FF")
NEON_GREEN = RgbColor.from_hex("#39FF14")
CRIMSON = RgbColor.from_hex("#FF1E3C")
ICE_WHITE = RgbColor.from_hex("#E6F7FF")


def _audio_frame(
    *,
    timestamp: float = 0.0,
    bands: dict[str, BandSignal] | None = None,
) -> AudioFrame:
    if not bands:
        return AudioFrame.silent(
            timestamp=timestamp,
            band_ids=("sub_bass", "kick", "mids", "highs"),
        )
    return AudioFrame(
        timestamp=timestamp,
        rms=max((sig.level for sig in bands.values()), default=0.0),
        peak=max((sig.level for sig in bands.values()), default=0.0),
        bands=bands,
        is_silent=all(sig.level == 0.0 and not sig.onset for sig in bands.values()),
    )


def _single_ring_topology(n: int = 16, *, is_ring: bool = True, reverse: bool = False, start_offset: int = 0) -> Topology:
    return Topology(
        controller_name="Test Controller",
        zone_index=0,
        total_leds=n,
        rings=(
            RingZone(
                id="ring_0",
                name="Test Ring",
                led_indices=tuple(range(n)),
                is_ring=is_ring,
                reverse=reverse,
                start_offset=start_offset,
            ),
        ),
    )


class TestBaseContractsAndRegistry:
    def test_layer_pixel_and_output_keep_hue_and_intensity_separate(self) -> None:
        pixel = LayerPixel(color=BLUE_ICE, intensity=0.4)
        assert pixel.color == BLUE_ICE
        assert pixel.intensity == pytest.approx(0.4)
        assert pixel.as_tuple() == (BLUE_ICE, 0.4)

        out = LayerOutput({0: pixel, 1: (NEON_GREEN, 0.0), 2: (CRIMSON, 0.75)})
        # Zero-intensity entries are pruned from sparse output.
        assert len(out) == 2
        assert 0 in out and 1 not in out and 2 in out
        assert out[0] == pixel
        assert out[2] == LayerPixel(CRIMSON, 0.75)

        with pytest.raises(TypeError):
            LayerPixel(color=BLUE_ICE, intensity=True)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            LayerPixel(color=BLUE_ICE, intensity=1.2)
        with pytest.raises(ValueError):
            LayerPixel(color=BLUE_ICE, intensity=math.nan)
        with pytest.raises(TypeError):
            LayerOutput({True: pixel})  # type: ignore[dict-item]
        with pytest.raises(ValueError):
            LayerOutput({-1: pixel})

    def test_merge_layer_pixel_picks_stronger_without_rgb_mixing(self) -> None:
        pixels: dict[int, LayerPixel] = {}
        merge_layer_pixel(pixels, 5, BLUE_ICE, 0.4)
        merge_layer_pixel(pixels, 5, CRIMSON, 0.3)
        assert pixels[5] == LayerPixel(BLUE_ICE, 0.4)

        merge_layer_pixel(pixels, 5, CRIMSON, 0.8)
        assert pixels[5] == LayerPixel(CRIMSON, 0.8)

    def test_param_schema_strict_validation_and_bool_rejection(self) -> None:
        dir_schema = ParamSchema(
            name="direction",
            label="Direction",
            value_type=ParamType.ENUM,
            default=1,
            choices=(-1, 1),
        )
        assert dir_schema.validate(1) == 1
        assert dir_schema.validate(-1) == -1
        # bool True == 1 in Python; ENUM validation must reject bool strictly.
        with pytest.raises(ValueError):
            dir_schema.validate(True)

        count_schema = ParamSchema(
            name="count",
            label="Count",
            value_type=ParamType.INT,
            default=1,
            min_value=0,
            max_value=8,
        )
        with pytest.raises(TypeError):
            count_schema.validate(True)
        with pytest.raises(ValueError):
            count_schema.validate(9)

        speed_schema = ParamSchema(
            name="speed",
            label="Speed",
            value_type=ParamType.FLOAT,
            default=0.5,
            min_value=0.0,
            max_value=10.0,
        )
        assert speed_schema.validate(2) == 2.0
        with pytest.raises(TypeError):
            speed_schema.validate(False)
        with pytest.raises(ValueError):
            speed_schema.validate(math.inf)

    def test_default_registry_and_custom_plugin_registration(self) -> None:
        registry = create_default_registry()
        assert registry.list_types() == (
            "audio_bubbles",
            "audio_comet",
            "band_flash",
            "fan_bounce",
            "fan_wave",
            "radial_ripple",
            "solid",
            "sparkle",
            "vu_arc",
        )

        descriptors = registry.describe_all()
        assert len(descriptors) == 9
        by_type = {d["layer_type"]: d for d in descriptors}
        assert "base_speed" in {p["name"] for p in by_type["audio_comet"]["params"]}
        assert "hold_ms" in {p["name"] for p in by_type["band_flash"]["params"]}
        assert "density" in {p["name"] for p in by_type["sparkle"]["params"]}
        assert "peak_hold_ms" in {p["name"] for p in by_type["vu_arc"]["params"]}
        assert "wavelength" in {p["name"] for p in by_type["fan_wave"]["params"]}
        assert "trail_decay_ms" in {p["name"] for p in by_type["fan_bounce"]["params"]}
        assert "duration_ms" in {p["name"] for p in by_type["radial_ripple"]["params"]}
        assert "expand_speed" in {p["name"] for p in by_type["audio_bubbles"]["params"]}

        class PulsePinLayer(EffectLayer):
            layer_type = "pulse_pin"
            metadata = LayerTypeInfo(
                layer_type="pulse_pin",
                display_name="Pulse Pin",
                description="Custom plugin pinning LED 0 at configured intensity.",
                params=(
                    ParamSchema(
                        name="intensity",
                        label="Intensity",
                        value_type=ParamType.FLOAT,
                        default=0.75,
                        min_value=0.0,
                        max_value=1.0,
                    ),
                ),
            )

            def reset(self) -> None:
                return None

            def render(self, dt: float, audio_frame: AudioFrame, topology: Topology) -> LayerOutput:
                self._validate_render_args(dt, audio_frame, topology)
                return LayerOutput({0: LayerPixel(self._spec.color, self._params["intensity"])})

        registry.register(PulsePinLayer)
        assert "pulse_pin" in registry
        with pytest.raises(ValueError):
            registry.register(PulsePinLayer)
        registry.register(PulsePinLayer, overwrite=True)

        spec = LayerSpec(
            id="custom_1",
            type="pulse_pin",
            color=CRIMSON,
            params={"intensity": 0.6},
        )
        layer = registry.create(spec)
        out = layer.render(1 / 60, _audio_frame(), _single_ring_topology(8))
        assert out[0] == LayerPixel(CRIMSON, 0.6)

        registry.unregister("pulse_pin")
        assert "pulse_pin" not in registry
        with pytest.raises(KeyError):
            registry.create(spec)

    def test_registry_rejects_abstract_and_incomplete_layer_subclasses(self) -> None:
        registry = create_default_registry()

        with pytest.raises(TypeError):
            registry.register(EffectLayer)

        class MissingRenderLayer(EffectLayer):
            layer_type = "missing_render"
            metadata = LayerTypeInfo(
                layer_type="missing_render",
                display_name="Missing Render",
                description="Incomplete subclass missing render().",
            )

            def reset(self) -> None:
                return None

        class MissingResetLayer(EffectLayer):
            layer_type = "missing_reset"
            metadata = LayerTypeInfo(
                layer_type="missing_reset",
                display_name="Missing Reset",
                description="Incomplete subclass missing reset().",
            )

            def render(self, dt: float, audio_frame: AudioFrame, topology: Topology) -> LayerOutput:
                return LayerOutput.empty()

        with pytest.raises(TypeError):
            registry.register(MissingRenderLayer)
        with pytest.raises(TypeError):
            registry.register(MissingResetLayer)
        assert "missing_render" not in registry
        assert "missing_reset" not in registry


class TestSolidLayer:
    def test_static_fill_and_brightness_only_modulation(self) -> None:
        topo = create_default_halo2_topology()
        static_spec = LayerSpec(id="hub", type="solid", zone_id="inner_ring", color=BLUE_ICE)
        layer = SolidLayer(static_spec)

        out = layer.render(1 / 60, _audio_frame(), topo)
        assert set(out.keys()) == set(range(8))
        for pixel in out.values():
            assert pixel.color == BLUE_ICE
            assert pixel.intensity == pytest.approx(1.0)

        reactive_spec = LayerSpec(
            id="hub_reactive",
            type="solid",
            zone_id="inner_ring",
            band_id="mids",
            color=BLUE_ICE,
            params={"min_brightness": 0.3, "audio_reactivity": 1.0},
        )
        reactive = SolidLayer(reactive_spec)
        quiet = reactive.render(1 / 60, _audio_frame(bands={"mids": BandSignal("mids", level=0.0)}), topo)
        mid = reactive.render(1 / 60, _audio_frame(bands={"mids": BandSignal("mids", level=0.5)}), topo)
        loud = reactive.render(1 / 60, _audio_frame(bands={"mids": BandSignal("mids", level=1.0)}), topo)

        assert quiet[0].color == mid[0].color == loud[0].color == BLUE_ICE
        assert quiet[0].intensity == pytest.approx(0.3)
        assert mid[0].intensity == pytest.approx(0.65)
        assert loud[0].intensity == pytest.approx(1.0)

    def test_missing_zone_and_invalid_dt_handling(self) -> None:
        topo = create_default_halo2_topology()
        layer = SolidLayer(LayerSpec(id="missing", type="solid", zone_id="nonexistent_ring", color=BLUE_ICE))
        assert len(layer.render(1 / 60, _audio_frame(), topo)) == 0

        with pytest.raises(ValueError):
            layer.render(-0.01, _audio_frame(), topo)
        with pytest.raises(TypeError):
            layer.render(True, _audio_frame(), topo)  # type: ignore[arg-type]


class TestAudioCometLayer:
    def test_circular_wrap_around_cw_and_ccw_across_seam(self) -> None:
        topo = _single_ring_topology(16, is_ring=True)

        # Clockwise comet: advance cleanly across 15 -> 0 seam.
        cw_spec = LayerSpec(
            id="cw",
            type="audio_comet",
            zone_id="ring_0",
            color=BLUE_ICE,
            params={
                "base_speed": 1.0,
                "direction": 1,
                "comet_count": 1,
                "tail_length": 0.5,
                "head_width": 1.0,
            },
        )
        cw = AudioCometLayer(cw_spec)
        # Position head at 15.5 LEDs (phase = 15.5 / 16).
        out_crossing = cw.render(15.5 / 16.0, _audio_frame(), topo)
        # Leading anti-alias lights LED 0 before crossing finishes; LED 15, 14, 13 form tail.
        assert out_crossing[0].intensity == pytest.approx(0.5, abs=1e-6)
        assert out_crossing[15].intensity > out_crossing[14].intensity > out_crossing[13].intensity > 0.0
        assert all(p.color == BLUE_ICE for p in out_crossing.values())

        # Step +0.5 LEDs across seam to exact LED 0 (phase wraps cleanly from 15.5/16 -> 0.0).
        out_wrapped = cw.render(0.5 / 16.0, _audio_frame(), topo)
        assert out_wrapped[0].intensity == pytest.approx(1.0)
        # Tail wraps seamlessly backwards onto 15, 14, 13, 12, 11, 10, 9 monotonically.
        tail_vals = [out_wrapped[idx].intensity for idx in (0, 15, 14, 13, 12, 11, 10, 9)]
        assert all(a > b for a, b in zip(tail_vals, tail_vals[1:]))
        # LED 8 is exactly at tail_length (8 LEDs behind) -> exact zero; LED 1 is ahead -> zero.
        assert 8 not in out_wrapped
        assert 1 not in out_wrapped

        # Counter-clockwise comet: advance cleanly across 0 -> 15 seam.
        ccw_spec = LayerSpec(
            id="ccw",
            type="audio_comet",
            zone_id="ring_0",
            color=CRIMSON,
            params={
                "base_speed": 1.0,
                "direction": -1,
                "comet_count": 1,
                "tail_length": 0.5,
                "head_width": 1.0,
            },
        )
        ccw = AudioCometLayer(ccw_spec)
        # Advance 0.5 LEDs CCW from 0.0 -> head_pos = 15.5.
        out_ccw_crossing = ccw.render(0.5 / 16.0, _audio_frame(), topo)
        # LED 0 is now 0.5 behind the CCW head; LED 15 is 0.5 ahead (leading ramp).
        assert out_ccw_crossing[15].intensity == pytest.approx(0.5, abs=1e-6)
        assert out_ccw_crossing[0].intensity > out_ccw_crossing[1].intensity > out_ccw_crossing[2].intensity > 0.0

        # Advance another 0.5 LEDs CCW -> head sits on LED 15, tail wraps seamlessly across 0, 1, 2...
        out_ccw_wrapped = ccw.render(0.5 / 16.0, _audio_frame(), topo)
        assert out_ccw_wrapped[15].intensity == pytest.approx(1.0)
        ccw_tail = [out_ccw_wrapped[idx].intensity for idx in (15, 0, 1, 2, 3, 4, 5, 6)]
        assert all(a > b for a, b in zip(ccw_tail, ccw_tail[1:]))
        assert all(p.color == CRIMSON for p in out_ccw_wrapped.values())

    def test_dual_opposing_comets_and_ring_start_offset_reverse(self) -> None:
        topo = _single_ring_topology(16, is_ring=True, reverse=True, start_offset=4)
        order = logical_order(topo.rings[0])
        spec = LayerSpec(
            id="dual",
            type="audio_comet",
            zone_id="ring_0",
            color=BLUE_ICE,
            params={"base_speed": 0.0, "comet_count": 2, "tail_length": 0.25},
        )
        layer = AudioCometLayer(spec)
        out = layer.render(0.0, _audio_frame(), topo)
        # Logical positions 0 and 8 map to physical order[0] and order[8] at peak 1.0.
        assert out[order[0]].intensity == pytest.approx(1.0)
        assert out[order[8]].intensity == pytest.approx(1.0)

    def test_spawn_on_hit_with_zero_base_speed_and_max_spawned(self) -> None:
        topo = _single_ring_topology(16, is_ring=True)
        spec = LayerSpec(
            id="spawner",
            type="audio_comet",
            zone_id="ring_0",
            band_id="kick",
            color=CRIMSON,
            params={
                "base_speed": 0.0,
                "comet_count": 0,
                "direction": -1,
                "spawn_on_hit": True,
                "max_spawned": 2,
                "spawn_speed": 2.0,
                "spawn_revolutions": 1.0,
                "tail_length": 0.35,
            },
        )
        layer = AudioCometLayer(spec)

        # Silent before any onset -> completely empty.
        assert len(layer.render(0.05, _audio_frame(), topo)) == 0
        assert layer.active_spawned_count == 0

        # Kick onset launches a spawned comet immediately.
        kick_hit = _audio_frame(bands={"kick": BandSignal("kick", level=0.9, onset=True, onset_strength=1.0)})
        out_hit = layer.render(0.0, kick_hit, topo)
        assert layer.active_spawned_count == 1
        assert out_hit[0].intensity == pytest.approx(1.0)
        assert out_hit[0].color == CRIMSON

        # Rapid hits respect max_spawned=2.
        layer.render(0.05, kick_hit, topo)
        layer.render(0.05, kick_hit, topo)
        assert layer.active_spawned_count == 2

        # After traveling > 1 full revolution at 2.0 rev/s (> 0.5 s), spawned comets expire cleanly.
        for _ in range(12):
            out_after = layer.render(0.05, _audio_frame(), topo)
        assert layer.active_spawned_count == 0
        assert len(out_after) == 0

    def test_speed_kick_drag_tail_punch_and_flip_on_hit(self) -> None:
        topo = _single_ring_topology(16, is_ring=True)

        # Compare phase progression with vs without speed_kick.
        base_spec = LayerSpec(
            id="base",
            type="audio_comet",
            zone_id="ring_0",
            band_id="kick",
            color=BLUE_ICE,
            params={"base_speed": 0.25, "speed_kick": 0.0, "tail_length": 0.3, "tail_punch": 0.0},
        )
        kicked_spec = LayerSpec(
            id="kicked",
            type="audio_comet",
            zone_id="ring_0",
            band_id="kick",
            color=BLUE_ICE,
            params={
                "base_speed": 0.25,
                "speed_kick": 1.5,
                "speed_drag": 5.0,
                "tail_length": 0.3,
                "tail_punch": 1.0,
            },
        )
        base_layer = AudioCometLayer(base_spec)
        kicked_layer = AudioCometLayer(kicked_spec)

        hit = _audio_frame(bands={"kick": BandSignal("kick", level=0.95, onset=True, onset_strength=1.0)})
        base_out = base_layer.render(0.05, hit, topo)
        kicked_out = kicked_layer.render(0.05, hit, topo)

        assert kicked_layer.speed_boost > 0.0
        assert kicked_layer.base_phase > base_layer.base_phase
        # Tail punch extends/brightens tail coverage relative to unpunched comet.
        assert sum(p.intensity for p in kicked_out.values()) > sum(p.intensity for p in base_out.values())

        # During silence, speed boost decays monotonically back toward base_speed.
        prev_boost = kicked_layer.speed_boost
        for _ in range(25):
            kicked_layer.render(0.05, _audio_frame(), topo)
            assert kicked_layer.speed_boost <= prev_boost
            prev_boost = kicked_layer.speed_boost
        assert kicked_layer.speed_boost < 0.05
        assert kicked_layer.effective_speed == pytest.approx(0.25, abs=0.05)

        # Flip on hit reverses direction on each onset.
        flip_spec = LayerSpec(
            id="flip",
            type="audio_comet",
            zone_id="ring_0",
            band_id="kick",
            color=BLUE_ICE,
            params={"base_speed": 0.5, "direction": 1, "flip_on_hit": True},
        )
        flip_layer = AudioCometLayer(flip_spec)
        assert flip_layer.direction_sign == 1
        flip_layer.render(0.1, hit, topo)
        assert flip_layer.direction_sign == -1
        # Phase wrapped backward from 0.0 to 0.95.
        assert flip_layer.base_phase == pytest.approx(0.95)
        flip_layer.render(0.1, hit, topo)
        assert flip_layer.direction_sign == 1
        assert flip_layer.base_phase == pytest.approx(0.0)

    def test_linear_zone_no_wrap_and_update_spec_preserves_phase(self) -> None:
        linear_topo = _single_ring_topology(10, is_ring=False)
        spec = LayerSpec(
            id="strip",
            type="audio_comet",
            zone_id="ring_0",
            color=BLUE_ICE,
            params={"base_speed": 0.2, "direction": 1, "tail_length": 0.4},
        )
        layer = AudioCometLayer(spec)
        out = layer.render(0.0, _audio_frame(), linear_topo)
        assert out[0].intensity == pytest.approx(1.0)
        # Linear strip must NOT wrap tail onto LED 9!
        assert 9 not in out

        layer.render(0.5, _audio_frame(), linear_topo)
        saved_phase = layer.base_phase
        assert saved_phase > 0.0
        layer.update_spec(
            LayerSpec(
                id="strip",
                type="audio_comet",
                zone_id="ring_0",
                color=NEON_GREEN,
                params={"base_speed": 0.4, "direction": 1, "tail_length": 0.6},
            )
        )
        assert layer.base_phase == pytest.approx(saved_phase)
        assert layer.spec.color == NEON_GREEN


class TestBandFlashLayer:
    def test_one_frame_attack_hold_and_strictly_monotonic_decay(self) -> None:
        topo = create_default_halo2_topology()
        spec = LayerSpec(
            id="bass_flash",
            type="band_flash",
            zone_id="outer_ring",
            band_id="sub_bass",
            color=NEON_GREEN,
            params={"hold_ms": 20.0, "decay_ms": 100.0, "decay_curve": 1.8, "pattern": "full"},
        )
        layer = BandFlashLayer(spec)

        # Silent before hit.
        assert len(layer.render(0.016, _audio_frame(), topo)) == 0

        # Frame 1: onset=True -> instant 1-frame snap to exact peak 1.0!
        onset_frame = _audio_frame(
            bands={"sub_bass": BandSignal("sub_bass", level=0.9, onset=True, onset_strength=1.0)}
        )
        out_snap = layer.render(0.016, onset_frame, topo)
        assert set(out_snap.keys()) == set(range(8, 24))
        assert all(p.color == NEON_GREEN and p.intensity == pytest.approx(1.0) for p in out_snap.values())

        # During hold_ms (10ms, then 20ms total) -> stays pinned at 1.0!
        out_hold_1 = layer.render(0.010, _audio_frame(), topo)
        out_hold_2 = layer.render(0.010, _audio_frame(), topo)
        assert out_hold_1[8].intensity == pytest.approx(1.0)
        assert out_hold_2[8].intensity == pytest.approx(1.0)

        # After hold_ms -> strictly monotonically decreasing over decay_ms to 0.0!
        decay_samples: list[float] = [1.0]
        for _ in range(10):
            out_step = layer.render(0.010, _audio_frame(), topo)
            val = out_step[8].intensity if 8 in out_step else 0.0
            if 8 in out_step:
                assert out_step[8].color == NEON_GREEN
            decay_samples.append(val)

        # Strictly decreasing until final exact zero at 120ms (20ms hold + 100ms decay).
        assert decay_samples[-1] == 0.0
        for earlier, later in zip(decay_samples, decay_samples[1:]):
            assert earlier > later or (earlier == 0.0 and later == 0.0)
        assert decay_samples[1] < 1.0 and decay_samples[-2] > 0.0

    def test_trigger_level_crossing_and_patterns(self) -> None:
        topo = create_default_halo2_topology()

        # trigger_level rising-edge crossing without onset=True.
        level_spec = LayerSpec(
            id="lvl_flash",
            type="band_flash",
            zone_id="outer_ring",
            band_id="sub_bass",
            color=CRIMSON,
            params={"hold_ms": 0.0, "decay_ms": 50.0, "trigger_level": 0.7, "pattern": "dual_opposite"},
        )
        layer = BandFlashLayer(level_spec)
        # Below threshold -> no trigger.
        assert len(layer.render(0.016, _audio_frame(bands={"sub_bass": BandSignal("sub_bass", level=0.5)}), topo)) == 0
        # Crosses upward above 0.7 -> fires dual_opposite on 16-LED outer_ring (8..23)!
        out = layer.render(0.016, _audio_frame(bands={"sub_bass": BandSignal("sub_bass", level=0.8)}), topo)
        # Logical indices {15, 0, 1} and {7, 8, 9} on outer_ring (physical 8..23) -> {23, 8, 9} and {15, 16, 17}.
        assert set(out.keys()) == {8, 9, 15, 16, 17, 23}
        assert all(p.intensity == pytest.approx(1.0) and p.color == CRIMSON for p in out.values())

        # Alternating pattern flips even/odd LEDs across consecutive hits.
        alt_spec = LayerSpec(
            id="alt_flash",
            type="band_flash",
            zone_id="inner_ring",
            band_id="kick",
            color=NEON_GREEN,
            params={"hold_ms": 10.0, "decay_ms": 50.0, "pattern": "alternating"},
        )
        alt = BandFlashLayer(alt_spec)
        hit = _audio_frame(bands={"kick": BandSignal("kick", level=0.9, onset=True)})
        out_even = alt.render(0.016, hit, topo)
        assert set(out_even.keys()) == {0, 2, 4, 6}
        out_odd = alt.render(0.016, hit, topo)
        assert set(out_odd.keys()) == {1, 3, 5, 7}


class TestSparkleLayer:
    def test_min_level_gating_decay_and_deterministic_seed(self) -> None:
        topo = create_default_halo2_topology()
        spec = LayerSpec(
            id="hi_sparkle",
            type="sparkle",
            zone_id="outer_ring",
            band_id="highs",
            color=ICE_WHITE,
            params={"density": 0.35, "decay_ms": 80.0, "min_level": 0.25, "seed": 42},
        )
        layer_a = SparkleLayer(spec)
        layer_b = SparkleLayer(spec)

        # Below min_level with no onset -> completely dark.
        quiet = _audio_frame(bands={"highs": BandSignal("highs", level=0.2, onset=False)})
        assert len(layer_a.render(0.016, quiet, topo)) == 0
        assert len(layer_b.render(0.016, quiet, topo)) == 0

        # Sequence of onset + sustained highs -> identical deterministic outputs across runs & reset().
        frames = [
            _audio_frame(bands={"highs": BandSignal("highs", level=0.9, onset=True, onset_strength=0.9)}),
            _audio_frame(bands={"highs": BandSignal("highs", level=0.65, onset=False)}),
            _audio_frame(bands={"highs": BandSignal("highs", level=0.75, onset=False)}),
            _audio_frame(),
        ]
        seq_a = [layer_a.render(0.02, f, topo) for f in frames]
        seq_b = [layer_b.render(0.02, f, topo) for f in frames]
        assert seq_a == seq_b
        assert len(seq_a[0]) >= 1
        assert all(led in range(8, 24) for out in seq_a for led in out.keys())
        assert all(p.color == ICE_WHITE for out in seq_a for p in out.values())

        # Resetting reproduces exact bit-for-bit identical sequence.
        layer_a.reset()
        seq_a_replay = [layer_a.render(0.02, f, topo) for f in frames]
        assert seq_a_replay == seq_a

        # Injectable random.Random also works deterministically.
        injected_a = SparkleLayer(
            LayerSpec(id="inj", type="sparkle", zone_id="outer_ring", band_id="highs", color=ICE_WHITE),
            rng=random.Random(99),
        )
        injected_b = SparkleLayer(
            LayerSpec(id="inj", type="sparkle", zone_id="outer_ring", band_id="highs", color=ICE_WHITE),
            rng=random.Random(99),
        )
        assert injected_a.render(0.02, frames[0], topo) == injected_b.render(0.02, frames[0], topo)

        # Decay cleanly removes all sparks after decay_ms elapses in silence.
        out_decayed = layer_a.render(0.10, _audio_frame(), topo)
        assert len(out_decayed) == 0
        assert layer_a.active_spark_count == 0
