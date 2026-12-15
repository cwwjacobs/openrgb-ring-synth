"""Tests for PresetStore atomic persistence, validation, and the 3 starter presets."""

from __future__ import annotations

from pathlib import Path

import pytest

from openrgb_ring_synth.compositor.engine import ZeroBleedCompositor
from openrgb_ring_synth.compositor.presets import (
    PresetStore,
    check_preset_topology,
    load_preset_file,
    save_preset_file,
    validate_preset_id,
)
from openrgb_ring_synth.compositor.registry import create_default_registry
from openrgb_ring_synth.models import (
    AudioFrame,
    BandSignal,
    BlendMode,
    LayerSpec,
    Preset,
    RgbColor,
    RingZone,
    Topology,
)
from openrgb_ring_synth.topology.store import (
    create_default_halo2_topology,
    create_multi_halo2_topology,
)

REPO_PRESETS_DIR = Path(__file__).resolve().parent.parent / "presets"


def _matches_base(pixel: RgbColor, base: RgbColor, *, gamma: float) -> bool:
    if pixel.is_black():
        return True
    base_g = (
        ((base.r / 255.0) ** gamma) * 255.0,
        ((base.g / 255.0) ** gamma) * 255.0,
        ((base.b / 255.0) ** gamma) * 255.0,
    )
    dom = max(range(3), key=lambda i: base_g[i])
    scale = pixel.as_tuple()[dom] / base_g[dom]
    return all(abs(pixel.as_tuple()[c] - base_g[c] * scale) <= 1.05 for c in range(3))


class TestStarterPresets:
    def test_starter_presets_load_validate_and_render_with_zero_bleed(self) -> None:
        store = PresetStore(REPO_PRESETS_DIR, registry=create_default_registry())
        topo = create_default_halo2_topology()

        ids = store.list_ids()
        expected_builtin = {
            "beat-relay-neon",
            "cascade-aurora",
            "crimson-pulse-vu",
            "cyber-split-vu",
            "dual-counter-comet",
            "ice-comet-bass-flash",
            "midnight-minimal",
            "ring-split-halo",
            "solid-clean-white",
            "studio-vu-ice",
            "warm-amber-chill",
        }
        assert expected_builtin.issubset(set(ids))
        assert len(ids) >= 11

        presets = {preset.id: preset for preset in store.list_presets()}
        topo5 = create_multi_halo2_topology(fan_count=5)
        for preset in presets.values():
            warnings = check_preset_topology(preset, topo)
            if preset.id == "ah06-prism":
                # Original Prism dedicates one band to each of five independent groups.
                assert len(warnings) == 4
                for group in range(2, 6):
                    assert any(f"group:halo2_fan_{group}" in w for w in warnings)
            else:
                assert warnings == ()
            assert check_preset_topology(preset, topo5) == ()

        # 1) Ice Comet + Bass Flash: #38A6FF AudioComet + #39FF14 BandFlash (cap=0.55, replace).
        ice_bass = presets["ice-comet-bass-flash"]
        assert ice_bass.name == "Ice Comet + Bass Flash"
        comet_spec = ice_bass.get_layer("ice_comet")
        flash_spec = ice_bass.get_layer("bass_flash")
        assert comet_spec.type == "audio_comet" and comet_spec.color == RgbColor.from_hex("#38A6FF")
        assert flash_spec.type == "band_flash" and flash_spec.color == RgbColor.from_hex("#39FF14")
        assert flash_spec.brightness_cap == pytest.approx(0.55)
        assert flash_spec.blend_mode is BlendMode.REPLACE

        # Render across bass onset and decay -> strictly pure blue-ice or neon-green, zero bleed.
        comp1 = ZeroBleedCompositor(ice_bass)
        hit = AudioFrame(
            timestamp=0.1,
            rms=0.9,
            peak=1.0,
            bands={"sub_bass": BandSignal("sub_bass", level=0.95, onset=True, onset_strength=1.0)},
            is_silent=False,
        )
        f_hit = comp1.render(1 / 60.0, hit, topo)
        assert all(w == "bass_flash" for w in f_hit.winning_layers)
        for px in f_hit.led_colors:
            assert _matches_base(px, flash_spec.color, gamma=ice_bass.gamma)

        for step in range(20):
            f_step = comp1.render(1 / 60.0, AudioFrame.silent(timestamp=0.2 + step / 60.0), topo)
            for px in f_step.led_colors:
                assert _matches_base(px, comet_spec.color, gamma=ice_bass.gamma) or _matches_base(
                    px, flash_spec.color, gamma=ice_bass.gamma
                )

        # 2) Dual Counter-Comet: CW blue-ice + kick-spawned CCW crimson on outer_ring.
        dual = presets["dual-counter-comet"]
        assert dual.name == "Dual Counter-Comet"
        cw_spec = dual.get_layer("cw_ice_comet")
        ccw_spec = dual.get_layer("ccw_kick_comet")
        assert cw_spec.zone_id == "outer_ring" and cw_spec.params["direction"] == 1
        assert ccw_spec.zone_id == "outer_ring" and ccw_spec.params["direction"] == -1
        assert ccw_spec.params["spawn_on_hit"] is True
        assert ccw_spec.color == RgbColor.from_hex("#FF1E3C")

        comp2 = ZeroBleedCompositor(dual)
        kick_hit = AudioFrame(
            timestamp=0.1,
            rms=0.9,
            peak=1.0,
            bands={"kick": BandSignal("kick", level=0.9, onset=True, onset_strength=1.0)},
            is_silent=False,
        )
        f_dual = comp2.render(1 / 60.0, kick_hit, topo)
        # Inner ring untouched (all black); outer ring has both CW blue-ice and spawned crimson.
        assert all(px.is_black() for px in f_dual.led_colors[:8])
        assert "ccw_kick_comet" in f_dual.winning_layers[8:]
        for px in f_dual.led_colors[8:]:
            assert _matches_base(px, cw_spec.color, gamma=dual.gamma) or _matches_base(
                px, ccw_spec.color, gamma=dual.gamma
            )

        # 3) Ring Split: inner_ring blue-ice solid + outer_ring crimson flash + highs sparkle.
        split = presets["ring-split-halo"]
        assert split.name == "Ring Split: Hub Base + Halo Bass"
        hub = split.get_layer("hub_ice_base")
        halo_bass = split.get_layer("halo_bass_flash")
        halo_sparkle = split.get_layer("halo_highs_sparkle")
        assert hub.zone_id == "inner_ring" and hub.type == "solid"
        assert halo_bass.zone_id == "outer_ring" and halo_bass.type == "band_flash"
        assert halo_sparkle.zone_id == "outer_ring" and halo_sparkle.type == "sparkle"

        comp3 = ZeroBleedCompositor(split)
        split_audio = AudioFrame(
            timestamp=0.1,
            rms=0.8,
            peak=0.9,
            bands={
                "sub_bass": BandSignal("sub_bass", level=0.9, onset=True, onset_strength=1.0),
                "highs": BandSignal("highs", level=0.85, onset=True, onset_strength=0.85),
            },
            is_silent=False,
        )
        f_split = comp3.render(1 / 60.0, split_audio, topo)
        assert all(w == "hub_ice_base" for w in f_split.winning_layers[:8])
        assert set(f_split.winning_layers[8:]).issubset({"halo_bass_flash", "halo_highs_sparkle"})
        assert "halo_highs_sparkle" in f_split.winning_layers[8:]


class TestPresetStorePersistence:
    def test_atomic_save_load_list_duplicate_delete_roundtrip(self, tmp_path: Path) -> None:
        store = PresetStore(tmp_path)
        assert store.list_ids() == ()

        preset = Preset(
            id="my-custom_preset-1",
            name="My Custom Preset",
            description="Round-trip test preset",
            gamma=2.4,
            master_brightness=0.85,
            fps=60,
            layers=(
                LayerSpec(
                    id="base",
                    type="solid",
                    zone_id="inner_ring",
                    color=RgbColor.from_hex("#38A6FF"),
                    params={"min_brightness": 0.5, "audio_reactivity": 0.25},
                ),
                LayerSpec(
                    id="flash",
                    type="band_flash",
                    zone_id="outer_ring",
                    band_id="sub_bass",
                    color=RgbColor.from_hex("#39FF14"),
                    brightness_cap=0.55,
                    blend_mode=BlendMode.FADE_BLACK,
                    params={"hold_ms": 30.0, "decay_ms": 140.0, "pattern": "dual_opposite"},
                ),
            ),
        )

        saved_path = store.save(preset)
        assert saved_path.is_file()
        # No leftover temporary atomic-write files.
        assert list(tmp_path.glob("*.tmp")) == []
        assert store.exists(preset.id) is True
        assert store.list_ids() == ("my-custom_preset-1",)

        loaded = store.load(preset.id)
        assert loaded == preset

        # Duplicate creates independent copy and protects against accidental overwrite.
        cloned = store.duplicate(preset.id, "my-copy")
        assert cloned.id == "my-copy"
        assert cloned.name == "My Custom Preset (Copy)"
        assert cloned.layers == preset.layers
        assert store.list_ids() == ("my-copy", "my-custom_preset-1")

        with pytest.raises(FileExistsError):
            store.duplicate(preset.id, "my-copy")
        overwritten = store.duplicate(preset.id, "my-copy", new_name="Renamed Copy", overwrite=True)
        assert overwritten.name == "Renamed Copy"

        # Delete removes file and raises FileNotFoundError unless missing_ok=True.
        assert store.delete("my-copy") is True
        assert store.exists("my-copy") is False
        with pytest.raises(FileNotFoundError):
            store.delete("my-copy")
        assert store.delete("my-copy", missing_ok=True) is False

        # Standalone file helpers round-trip cleanly.
        standalone = tmp_path / "exported.json"
        save_preset_file(preset, standalone)
        assert load_preset_file(standalone) == preset

    @pytest.mark.parametrize(
        "bad_id",
        [
            "",
            " ",
            "../evil",
            "..",
            "/etc/passwd",
            "a/b",
            "a\\b",
            ".hidden",
            "-leading-dash",
            "has space",
            "evil\n",
            "valid\n",
            "evil\r",
            "evil\r\n",
            "a\nb",
            "a\x00b",
        ],
    )
    def test_preset_id_rejects_path_traversal_and_invalid_slugs(
        self,
        tmp_path: Path,
        bad_id: str,
    ) -> None:
        store = PresetStore(tmp_path)
        with pytest.raises(ValueError):
            validate_preset_id(bad_id)
        with pytest.raises(ValueError):
            store.preset_path(bad_id)

    def test_preset_store_rejects_newline_ids_across_all_operations(
        self,
        tmp_path: Path,
    ) -> None:
        store = PresetStore(tmp_path)
        valid_preset = Preset(
            id="clean-base",
            name="Clean Base",
            layers=(LayerSpec(id="l1", type="solid"),),
        )
        store.save(valid_preset)

        for bad_id in ("evil\n", "evil\r", "evil\r\n", "a\nb"):
            bad_preset = Preset(
                id=bad_id,
                name="Bad",
                layers=(LayerSpec(id="l1", type="solid"),),
            )
            with pytest.raises(ValueError):
                store.save(bad_preset)
            with pytest.raises(ValueError):
                store.load(bad_id)
            with pytest.raises(ValueError):
                store.duplicate("clean-base", bad_id)
            with pytest.raises(ValueError):
                store.delete(bad_id)

        # Stray file on disk with a trailing newline in its stem is also excluded from list_ids().
        (tmp_path / "stray\n.json").write_text("{}", encoding="utf-8")
        assert store.list_ids() == ("clean-base",)

    def test_corrupt_json_id_mismatch_invalid_layers_and_topology_warnings(
        self,
        tmp_path: Path,
    ) -> None:
        store = PresetStore(tmp_path)

        # Corrupt JSON.
        (tmp_path / "corrupt.json").write_text("{not valid json", encoding="utf-8")
        with pytest.raises(ValueError):
            store.load("corrupt")

        # Filename/id mismatch.
        valid_preset = Preset(
            id="actual-id",
            name="Actual",
            layers=(LayerSpec(id="l1", type="solid"),),
        )
        save_preset_file(valid_preset, tmp_path / "wrong-name.json")
        with pytest.raises(ValueError):
            store.load("wrong-name")

        # Unknown layer type rejected when validate_layers=True.
        bad_layer_preset = Preset(
            id="bad-layer",
            name="Bad Layer",
            layers=(LayerSpec(id="l1", type="unknown_effect"),),
        )
        with pytest.raises(KeyError):
            store.save(bad_layer_preset)

        # check_preset_topology warns cleanly when zone_id is missing from a topology.
        small_topo = Topology(
            controller_name="Single",
            zone_index=0,
            total_leds=8,
            rings=(RingZone(id="inner_ring", name="Inner Only", led_indices=tuple(range(8))),),
        )
        split_preset = PresetStore(REPO_PRESETS_DIR).load("ring-split-halo")
        warnings = check_preset_topology(split_preset, small_topo)
        assert len(warnings) == 2
        assert all("outer_ring" in msg for msg in warnings)
