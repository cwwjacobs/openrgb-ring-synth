"""Unit tests for shared typed contracts, validation, and JSON serialization."""

from __future__ import annotations

import json
import math
import pytest

from openrgb_ring_synth import (
    BLACK,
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


class TestRgbColor:
    def test_hex_parse_and_format(self) -> None:
        ice = RgbColor.from_hex("#00d4ff")
        assert ice == RgbColor(0, 212, 255)
        assert ice.to_hex() == "#00D4FF"
        assert RgbColor.from_hex("ff0033") == RgbColor(255, 0, 51)
        assert RgbColor.from_hex("  #12AB34 ") == RgbColor(0x12, 0xAB, 0x34)

    @pytest.mark.parametrize("bad_hex", ["", "#FFF", "#12345G", "#1234567", "not-a-color"])
    def test_invalid_hex_rejected(self, bad_hex: str) -> None:
        with pytest.raises(ValueError):
            RgbColor.from_hex(bad_hex)

    def test_direct_validation_rejects_out_of_range_and_bool(self) -> None:
        with pytest.raises(ValueError):
            RgbColor(-1, 0, 0)
        with pytest.raises(ValueError):
            RgbColor(0, 256, 0)
        with pytest.raises(TypeError):
            RgbColor(True, 0, 0)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            RgbColor(12.5, 0, 0)  # type: ignore[arg-type]

    def test_clamped_and_scaling_and_gamma(self) -> None:
        assert RgbColor.clamped(-10, 127.6, 999) == RgbColor(0, 128, 255)
        with pytest.raises(ValueError):
            RgbColor.clamped(math.nan, 0, 0)
        with pytest.raises(ValueError):
            RgbColor.clamped(math.inf, 0, 0)

        neon_green = RgbColor(0, 255, 0)
        assert neon_green.scaled(0.0) == BLACK
        assert neon_green.scaled(0.5) == RgbColor(0, 128, 0)
        assert neon_green.scaled(1.5) == neon_green
        assert neon_green.scaled(-0.5) == BLACK

        mid_blue = RgbColor(0, 0, 128)
        gamma_applied = mid_blue.with_gamma(2.2)
        assert gamma_applied.r == 0
        assert gamma_applied.g == 0
        assert 0 < gamma_applied.b < 128
        assert WHITE.with_gamma(2.2) == WHITE
        assert BLACK.with_gamma(2.2) == BLACK

    def test_openrgb_bytes_and_dict_roundtrip(self) -> None:
        color = RgbColor(12, 200, 255)
        raw = color.to_openrgb_bytes()
        assert raw == bytes([12, 200, 255, 0])
        assert RgbColor.from_openrgb_bytes(raw) == color
        with pytest.raises(ValueError):
            RgbColor.from_openrgb_bytes(b"\x01\x02\x03")

        payload = color.to_dict()
        assert payload == {"r": 12, "g": 200, "b": 255, "hex": "#0CC8FF"}
        assert RgbColor.from_dict(payload) == color
        assert RgbColor.from_dict({"hex": "#0CC8FF"}) == color
        assert RgbColor.from_dict("#0CC8FF") == color
        assert RgbColor.parse([12, 200, 255]) == color

        with pytest.raises(ValueError):
            RgbColor.from_dict({"r": 255, "g": 0, "b": 0, "hex": "#00FF00"})


class TestRingZoneAndTopology:
    def test_ring_zone_validation_and_roundtrip(self) -> None:
        ring = RingZone(
            id="outer_ring",
            name="Outer Halo",
            led_indices=[8, 9, 10, 11],  # type: ignore[arg-type]
            is_ring=True,
            reverse=True,
            start_offset=2,
            group="cpu_push",
        )
        assert ring.led_indices == (8, 9, 10, 11)
        assert len(ring) == 4
        reloaded = RingZone.from_dict(json.loads(json.dumps(ring.to_dict())))
        assert reloaded == ring

        with pytest.raises(ValueError):
            RingZone(id="empty", name="Empty", led_indices=())
        with pytest.raises(ValueError):
            RingZone(id="dup", name="Dup", led_indices=(0, 1, 1))
        with pytest.raises(ValueError):
            RingZone(id="neg", name="Neg", led_indices=(-1, 0))

    def test_topology_validation_and_json_roundtrip(self) -> None:
        inner = RingZone(id="inner_ring", name="Inner", led_indices=tuple(range(0, 8)))
        outer = RingZone(id="outer_ring", name="Outer", led_indices=tuple(range(8, 24)))
        topo = Topology(
            controller_name="ASUS PRIME B550M-A WIFI II",
            zone_index=1,
            total_leds=24,
            rings=(inner, outer),
            name="Test Halo2",
            description="Dual-loop test layout",
        )
        assert topo.ring_ids() == ("inner_ring", "outer_ring")
        assert topo.get_ring("inner_ring") == inner
        with pytest.raises(KeyError):
            topo.get_ring("missing")

        reloaded = Topology.from_dict(json.loads(json.dumps(topo.to_dict())))
        assert reloaded == topo

    def test_topology_rejects_reserved_ids_duplicates_and_oob_leds(self) -> None:
        with pytest.raises(ValueError):
            Topology(
                controller_name="ASUS",
                zone_index=0,
                total_leds=8,
                rings=(RingZone(id="all", name="Bad", led_indices=(0, 1)),),
            )
        with pytest.raises(ValueError):
            Topology(
                controller_name="ASUS",
                zone_index=0,
                total_leds=8,
                rings=(RingZone(id="group:fans", name="Bad", led_indices=(0, 1)),),
            )
        with pytest.raises(ValueError):
            Topology(
                controller_name="ASUS",
                zone_index=0,
                total_leds=8,
                rings=(
                    RingZone(id="r1", name="R1", led_indices=(0, 1)),
                    RingZone(id="r1", name="R1 dup", led_indices=(2, 3)),
                ),
            )
        with pytest.raises(ValueError):
            Topology(
                controller_name="ASUS",
                zone_index=0,
                total_leds=8,
                rings=(RingZone(id="r1", name="OOB", led_indices=(0, 8)),),
            )


class TestAudioContracts:
    def test_default_band_configs_and_validation(self) -> None:
        bands = default_band_configs()
        assert [b.id for b in bands] == ["sub_bass", "kick", "mids", "highs"]
        assert bands[0].low_hz == 20.0 and bands[0].high_hz == 75.0
        assert bands[-1].low_hz == 5000.0 and bands[-1].high_hz == 16000.0

        for band in bands:
            reloaded = BandConfig.from_dict(json.loads(json.dumps(band.to_dict())))
            assert reloaded == band

        with pytest.raises(ValueError):
            BandConfig(id="bad", name="Bad", low_hz=200.0, high_hz=100.0)
        with pytest.raises(ValueError):
            BandConfig(id="bad", name="Bad", low_hz=0.0, high_hz=100.0)

    def test_audio_frame_and_band_signal_roundtrip(self) -> None:
        frame = AudioFrame(
            timestamp=1234.5,
            sample_rate=48000,
            rms=0.42,
            peak=0.88,
            bands={
                "sub_bass": BandSignal(
                    band_id="sub_bass",
                    level=0.9,
                    raw_energy=1.25,
                    baseline=0.3,
                    flux=0.95,
                    onset=True,
                    onset_strength=0.85,
                ),
                "highs": BandSignal(band_id="highs", level=0.15),
            },
            is_silent=False,
            source_connected=True,
            sequence=77,
        )
        assert frame.band("sub_bass").onset is True
        assert frame.band("missing_band") == BandSignal(band_id="missing_band", level=0.0)

        reloaded = AudioFrame.from_dict(json.loads(json.dumps(frame.to_dict())))
        assert reloaded == frame

        silent = AudioFrame.silent(timestamp=10.0, band_ids=["sub_bass", "kick"], source_connected=False)
        assert silent.is_silent is True
        assert silent.source_connected is False
        assert silent.band("sub_bass").level == 0.0

    def test_audio_frame_rejects_mismatched_band_key(self) -> None:
        with pytest.raises(ValueError):
            AudioFrame(
                timestamp=1.0,
                bands={"sub_bass": BandSignal(band_id="kick", level=0.5)},
            )


class TestLayerSpecAndPreset:
    def test_layer_spec_defaults_and_zero_bleed_blend_enforcement(self) -> None:
        layer = LayerSpec(
            id="ice_comet",
            type="audio_comet",
            zone_id="outer_ring",
            band_id="sub_bass",
            color="#00D4FF",  # type: ignore[arg-type]
            secondary_color="#39FF14",  # type: ignore[arg-type]
            brightness_cap=0.75,
            params={"speed": 1.4, "tail_length": 6, "flip_on_onset": True},
        )
        assert layer.name == "ice_comet"
        assert layer.blend_mode == BlendMode.REPLACE
        assert layer.color == RgbColor(0, 212, 255)
        assert layer.secondary_color == RgbColor(57, 255, 20)

        fade_layer = LayerSpec(id="flash", type="band_flash", blend_mode="fade_black")  # type: ignore[arg-type]
        assert fade_layer.blend_mode == BlendMode.FADE_BLACK

        with pytest.raises(ValueError):
            LayerSpec(id="bad", type="solid", blend_mode="screen")  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            LayerSpec(id="bad", type="solid", blend_mode="additive")  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            LayerSpec(id="bad", type="solid", brightness_cap=1.2)

    def test_preset_full_json_roundtrip_and_validation(self) -> None:
        preset = Preset(
            id="ice_comet_bass_flash",
            name="Ice Comet + Bass Flash",
            description="Discrete locked ice-blue comet with sharp neon-green bass onset flash.",
            gamma=2.2,
            master_brightness=0.9,
            fps=60,
            bands=default_band_configs(),
            layers=(
                LayerSpec(
                    id="base_ice",
                    type="audio_comet",
                    name="Outer Ice Comet",
                    zone_id="outer_ring",
                    band_id="kick",
                    color=RgbColor.from_hex("#00D4FF"),
                    brightness_cap=0.95,
                    blend_mode=BlendMode.REPLACE,
                    params={"base_speed": 0.6, "tail_leds": 6},
                ),
                LayerSpec(
                    id="bass_flash",
                    type="band_flash",
                    name="Inner Bass Flash",
                    zone_id="inner_ring",
                    band_id="sub_bass",
                    color=RgbColor.from_hex("#39FF14"),
                    brightness_cap=0.55,
                    blend_mode=BlendMode.FADE_BLACK,
                    params={"decay_ms": 140},
                ),
            ),
        )
        encoded = json.dumps(preset.to_dict(), indent=2)
        decoded = Preset.from_dict(json.loads(encoded))
        assert decoded == preset
        assert decoded.get_band("sub_bass").high_hz == 75.0
        assert decoded.get_layer("bass_flash").color.to_hex() == "#39FF14"

        with pytest.raises(ValueError):
            Preset(id="bad", name="Bad", gamma=0.1)
        with pytest.raises(ValueError):
            Preset(id="bad", name="Bad", fps=0)
        with pytest.raises(ValueError):
            Preset(
                id="dup_layer",
                name="Dup",
                layers=(
                    LayerSpec(id="same", type="solid"),
                    LayerSpec(id="same", type="solid"),
                ),
            )
