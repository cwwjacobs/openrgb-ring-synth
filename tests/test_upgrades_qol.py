"""Regression & QoL tests for multi-fan zone roles, new layers, audio switching, session persistence, and desktop client."""

from __future__ import annotations

from pathlib import Path
import shutil
import threading
import time

import pytest

from openrgb_ring_synth.audio.capture import (
    DEFAULT_MONITOR_DEVICE,
    CaptureConfig,
    PipeWireMonitorCapture,
    parse_pactl_monitor_sources,
)
from openrgb_ring_synth.compositor.audio_bubbles_layer import AudioBubblesLayer
from openrgb_ring_synth.compositor.engine import ZeroBleedCompositor
from openrgb_ring_synth.compositor.fan_bounce_layer import FanBounceLayer
from openrgb_ring_synth.compositor.fan_wave_layer import FanWaveLayer
from openrgb_ring_synth.compositor.presets import PresetStore, check_preset_topology
from openrgb_ring_synth.compositor.radial_ripple_layer import RadialRippleLayer
from openrgb_ring_synth.compositor.vu_arc_layer import VuArcLayer
from openrgb_ring_synth.desktop.client import EngineClient
from openrgb_ring_synth.engine import RingSynthEngine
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
from openrgb_ring_synth.sdk.client import OpenRGBClient
from openrgb_ring_synth.sdk.mock_server import MockOpenRGBServer, make_default_asus_controller
from openrgb_ring_synth.topology.geometry import resolve_zone_rings
from openrgb_ring_synth.topology.store import (
    create_default_halo2_topology,
    create_multi_halo2_topology,
)
from openrgb_ring_synth.web.server import LocalWebServer

REPO_PRESETS_DIR = Path(__file__).resolve().parents[1] / "presets"


def _matches_base(pixel: RgbColor, base: RgbColor, *, gamma: float = 2.2) -> bool:
    if pixel.is_black():
        return True
    base_g = tuple(
        round(255.0 * ((ch / 255.0) ** gamma)) if ch > 0 else 0 for ch in base.as_tuple()
    )
    dom = max(range(3), key=lambda i: base_g[i])
    if base_g[dom] == 0:
        return False
    scale = pixel.as_tuple()[dom] / base_g[dom]
    return all(abs(pixel.as_tuple()[c] - base_g[c] * scale) <= 1.15 for c in range(3))


def _copy_presets(dst: Path) -> Path:
    dst.mkdir(parents=True, exist_ok=True)
    for src in REPO_PRESETS_DIR.glob("*.json"):
        shutil.copy2(src, dst / src.name)
    return dst


def test_role_selectors_and_legacy_aliasing_on_5_fans() -> None:
    topo1 = create_default_halo2_topology()
    topo5 = create_multi_halo2_topology(fan_count=5)

    assert [r.id for r in resolve_zone_rings(topo1, "role:inner")] == ["inner_ring"]
    assert [r.id for r in resolve_zone_rings(topo1, "role:outer")] == ["outer_ring"]

    assert [r.id for r in resolve_zone_rings(topo5, "role:inner")] == [
        f"fan_{i}_inner" for i in range(1, 6)
    ]
    assert [r.id for r in resolve_zone_rings(topo5, "role:outer")] == [
        f"fan_{i}_outer" for i in range(1, 6)
    ]

    # Legacy preset zone IDs automatically alias across all 5 fans
    assert [r.id for r in resolve_zone_rings(topo5, "inner_ring")] == [
        f"fan_{i}_inner" for i in range(1, 6)
    ]
    assert [r.id for r in resolve_zone_rings(topo5, "outer_ring")] == [
        f"fan_{i}_outer" for i in range(1, 6)
    ]

    # Single-ring topology without *_outer still raises KeyError for outer_ring
    only_inner = Topology(
        controller_name="Test",
        zone_index=0,
        total_leds=8,
        rings=(RingZone(id="inner_ring", name="Inner", led_indices=tuple(range(8))),),
    )
    with pytest.raises(KeyError):
        resolve_zone_rings(only_inner, "outer_ring")


def test_new_layers_render_with_zero_hue_bleed_on_5_fans() -> None:
    topo5 = create_multi_halo2_topology(fan_count=5)
    blue = RgbColor.from_hex("#38A6FF")
    gold = RgbColor.from_hex("#FFB830")
    teal = RgbColor.from_hex("#00D4AA")
    lime = RgbColor.from_hex("#39FF14")

    # 1. VuArcLayer: grows on kick and holds peak dot in secondary_color with zero mixing
    vu = VuArcLayer(
        LayerSpec(
            id="vu1",
            type="vu_arc",
            zone_id="role:outer",
            band_id="kick",
            color=blue,
            secondary_color=gold,
            params={"mode": "mirror", "sensitivity": 1.5, "peak_hold_ms": 200.0},
        )
    )
    loud = AudioFrame(
        timestamp=0.1,
        rms=0.8,
        peak=0.9,
        bands={"kick": BandSignal("kick", level=0.85, onset=True, onset_strength=0.9)},
        is_silent=False,
    )
    out_vu = vu.render(1 / 60.0, loud, topo5)
    assert len(out_vu) > 0
    colors_seen = {px.color for px in out_vu.values()}
    assert colors_seen.issubset({blue, gold})
    assert gold in colors_seen
    # Quiet frame keeps peak dot held above decayed bar
    out_vu_quiet = vu.render(0.05, AudioFrame.silent(timestamp=0.15), topo5)
    assert gold in {px.color for px in out_vu_quiet.values()}

    # 2. FanWaveLayer: cascades smoothly across all 5 fans using locked hue only
    wave = FanWaveLayer(
        LayerSpec(
            id="wave1",
            type="fan_wave",
            zone_id="all",
            band_id="mids",
            color=teal,
            params={"speed": 0.5, "wavelength": 1.0, "phase_mode": "per_fan"},
        )
    )
    out_wave = wave.render(0.2, AudioFrame.silent(timestamp=0.2), topo5)
    assert len(out_wave) == 120
    assert {px.color for px in out_wave.values()} == {teal}
    # Different fans have distinct wave brightnesses
    fan_intensities = {round(out_wave[i * 24].intensity, 3) for i in range(5)}
    assert len(fan_intensities) >= 3

    # 3. FanBounceLayer: steps fan-to-fan on kick onsets with locked hues
    bounce = FanBounceLayer(
        LayerSpec(
            id="bounce1",
            type="fan_bounce",
            zone_id="all",
            band_id="kick",
            color=blue,
            secondary_color=lime,
            params={"step_on_hit": True, "auto_step_s": 0.0, "trail_decay_ms": 300.0, "bounce": True},
        )
    )
    f0 = bounce.render(1 / 60.0, AudioFrame.silent(timestamp=0.0), topo5)
    assert bounce.current_slot == 0
    assert len(f0) == 24
    f1 = bounce.render(1 / 60.0, loud, topo5)
    assert bounce.current_slot == 1
    assert {px.color for px in f1.values()}.issubset({blue, lime})
    assert lime in {px.color for px in f1.values()}


def test_all_11_presets_render_zero_bleed_on_5_fan_topology() -> None:
    store = PresetStore(REPO_PRESETS_DIR)
    topo5 = create_multi_halo2_topology(fan_count=5)
    hit = AudioFrame(
        timestamp=0.1,
        rms=0.85,
        peak=0.95,
        bands={
            "sub_bass": BandSignal("sub_bass", level=0.9, onset=True, onset_strength=0.95),
            "kick": BandSignal("kick", level=0.85, onset=True, onset_strength=0.9),
            "mids": BandSignal("mids", level=0.75, onset=False, onset_strength=0.0),
            "highs": BandSignal("highs", level=0.8, onset=True, onset_strength=0.85),
        },
        is_silent=False,
    )
    for preset in store.list_presets():
        assert check_preset_topology(preset, topo5) == ()
        allowed: list[RgbColor] = []
        for layer in preset.layers:
            allowed.append(layer.color)
            if layer.secondary_color is not None:
                allowed.append(layer.secondary_color)
        comp = ZeroBleedCompositor(preset)
        frame = comp.render(1 / 60.0, hit, topo5)
        assert any(not c.is_black() for c in frame.led_colors), f"{preset.id} rendered pitch black on 5 fans!"
        for px in frame.led_colors:
            assert any(_matches_base(px, base, gamma=preset.gamma) for base in allowed), (
                f"Cross-hue bleed in preset {preset.id}: {px}"
            )


def test_duplicate_preset_preserves_unsaved_live_edits(tmp_path: Path) -> None:
    presets_dir = _copy_presets(tmp_path / "presets")
    engine = RingSynthEngine(
        topology=create_multi_halo2_topology(fan_count=5),
        topology_path=tmp_path / "topology.json",
        presets_dir=presets_dir,
        initial_preset="ice-comet-bass-flash",
        enable_audio=False,
        enable_sdk=False,
    )
    # Make a live unsaved color edit
    engine.update_layer("ice_comet", {"color": "#FF8800"})
    assert engine.get_state()["dirty"] is True

    # Duplicate active preset -> must capture #FF8800, NOT stale #38A6FF from disk
    cloned = engine.duplicate_preset(
        "ice-comet-bass-flash",
        "custom-amber-comet",
        new_name="Custom Amber Comet",
        activate=True,
    )
    assert cloned.id == "custom-amber-comet"
    assert cloned.get_layer("ice_comet").color == RgbColor.from_hex("#FF8800")
    # Original preset on disk remains untouched
    orig = engine.preset_store.load("ice-comet-bass-flash")
    assert orig.get_layer("ice_comet").color == RgbColor.from_hex("#38A6FF")


def test_session_persistence_restores_active_preset_and_audio_device(tmp_path: Path) -> None:
    presets_dir = _copy_presets(tmp_path / "presets")
    session_file = tmp_path / "session.json"

    engine1 = RingSynthEngine(
        topology=create_multi_halo2_topology(fan_count=5),
        topology_path=tmp_path / "topology.json",
        presets_dir=presets_dir,
        session_path=session_file,
        enable_audio=True,
        enable_sdk=False,
    )
    engine1.activate_preset("studio-vu-ice")
    engine1.set_audio_device("alsa_output.pci-0000_01_00.1.hdmi-stereo.monitor")
    assert session_file.is_file()

    # Second boot with no explicit initial_preset or audio_config restores both
    engine2 = RingSynthEngine(
        topology=create_multi_halo2_topology(fan_count=5),
        topology_path=tmp_path / "topology.json",
        presets_dir=presets_dir,
        session_path=session_file,
        enable_audio=True,
        enable_sdk=False,
    )
    assert engine2.preset.id == "studio-vu-ice"
    assert engine2.audio_capture.config.device == "alsa_output.pci-0000_01_00.1.hdmi-stereo.monitor"


def test_parse_pactl_sources_excludes_microphones_and_set_device_validates() -> None:
    sample_pactl = """
Source #60
\tState: SUSPENDED
\tName: alsa_output.pci-0000_01_00.1.hdmi-stereo.monitor
\tDescription: Monitor of GP104 HDMI [LS24DG30X]
\tMonitor of Sink: alsa_output.pci-0000_01_00.1.hdmi-stereo
Source #62
\tState: SUSPENDED
\tName: alsa_input.pci-0000_0c_00.6.analog-stereo
\tDescription: Family 17h/19h Analog Stereo Mic
\tMonitor of Sink: n/a
Source #85
\tState: RUNNING
\tName: bluez_output.88_0E_85_58_59_F6.1.monitor
\tDescription: Monitor of soundcore Q20i
\tMonitor of Sink: bluez_output.88_0E_85_58_59_F6.1
"""
    sources = parse_pactl_monitor_sources(
        sample_pactl,
        default_sink="bluez_output.88_0E_85_58_59_F6.1",
    )
    devices = [s["device"] for s in sources]
    assert devices == [
        DEFAULT_MONITOR_DEVICE,
        "alsa_output.pci-0000_01_00.1.hdmi-stereo.monitor",
        "bluez_output.88_0E_85_58_59_F6.1.monitor",
    ]
    assert sources[0]["label"] == "System Default Output (soundcore Q20i)"
    assert sources[2]["label"] == "soundcore Q20i"

    cap = PipeWireMonitorCapture(CaptureConfig(device=DEFAULT_MONITOR_DEVICE))
    assert cap.set_device("alsa_output.pci-0000_01_00.1.hdmi-stereo.monitor").endswith(".monitor")
    assert "--device=alsa_output.pci-0000_01_00.1.hdmi-stereo.monitor" in cap.command()
    with pytest.raises(ValueError):
        cap.set_device("alsa_input.pci-0000_0c_00.6.analog-stereo")
    with pytest.raises(ValueError):
        cap.set_device("@DEFAULT_SOURCE@")


def test_new_api_routes_and_desktop_client_ws_roundtrip(tmp_path: Path) -> None:
    presets_dir = _copy_presets(tmp_path / "presets")
    engine = RingSynthEngine(
        topology=create_default_halo2_topology(),
        topology_path=tmp_path / "topology.json",
        presets_dir=presets_dir,
        session_path=tmp_path / "session.json",
        enable_audio=True,
        enable_sdk=False,
    )
    with LocalWebServer(engine, port=0, telemetry_hz=20.0) as server:
        client = EngineClient(server.url)
        state = client.get_state()
        assert len(state["presets"]) >= 11
        assert all("colors" in p for p in state["presets"])

        # Switch to 5-fan Halo2 layout via POST /api/v1/topology/halo2
        topo_resp = client.apply_halo2_layout(5)
        assert topo_resp["topology"]["total_leds"] == 120
        assert len(topo_resp["topology"]["rings"]) == 10
        assert topo_resp["warnings"] == []

        # Query & switch audio source via /api/v1/audio/*
        src_resp = client.get_audio_sources()
        assert isinstance(src_resp["sources"], list)
        assert src_resp["sources"][0]["device"] == DEFAULT_MONITOR_DEVICE
        sw_resp = client.set_audio_device("alsa_output.test.monitor")
        assert sw_resp["audio"]["device"] == "alsa_output.test.monitor"

        # Verify desktop WS client receives live telemetry frames cleanly
        received: list[dict[str, object]] = []
        got_telemetry = threading.Event()

        def _on_msg(msg: dict[str, object]) -> None:
            received.append(msg)
            if msg.get("type") == "telemetry":
                got_telemetry.set()

        client.start_telemetry_stream(on_message=_on_msg, on_status=lambda _c: None)
        try:
            engine.step(1 / 60.0)
            assert got_telemetry.wait(timeout=2.5), f"Did not receive telemetry over WS; got {received}"
        finally:
            client.stop_telemetry_stream()


def test_engine_auto_resizes_openrgb_zone_when_fan_count_changes(tmp_path: Path) -> None:
    presets_dir = _copy_presets(tmp_path / "presets")
    with MockOpenRGBServer(
        host="127.0.0.1",
        port=0,
        controllers=[make_default_asus_controller(addressable_leds=120)],
    ) as server:
        sdk = OpenRGBClient(host="127.0.0.1", port=server.port, connect_timeout=1.0)
        engine = RingSynthEngine(
            topology=create_multi_halo2_topology(fan_count=5),
            topology_path=tmp_path / "topology.json",
            presets_dir=presets_dir,
            initial_preset="solid-clean-white",
            enable_audio=False,
            sdk_client=sdk,
        )
        engine.step(1 / 60.0)
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and len(server.get_zone_colors(0, 1)) != 120:
            time.sleep(0.01)
        assert len(server.get_zone_colors(0, 1)) == 120

        # Switching to 6 fans (144 LEDs) automatically resizes the OpenRGB zone to 144 LEDs!
        engine.apply_halo2_layout(6, persist=True)
        engine.step(1 / 60.0)
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            zcolors = server.get_zone_colors(0, 1)
            if len(zcolors) == 144 and any(not c.is_black() for c in zcolors[120:]):
                break
            time.sleep(0.01)
        zcolors = server.get_zone_colors(0, 1)
        assert len(zcolors) == 144
        assert any(not c.is_black() for c in zcolors[120:])
        sdk.disconnect()


def test_radial_ripple_propagates_center_to_outer_over_living_sub_bass() -> None:
    topo = create_multi_halo2_topology(fan_count=6)
    purple = RgbColor.from_hex("#7B1FFF")
    pink = RgbColor.from_hex("#FF1493")
    cyan = RgbColor.from_hex("#00E5FF")

    ripple = RadialRippleLayer(
        LayerSpec(
            id="drop1",
            type="radial_ripple",
            zone_id="all",
            band_id="kick",
            color=cyan,
            secondary_color=pink,
            params={"duration_ms": 400.0, "hub_ratio": 0.3, "wave_width": 0.28},
        )
    )
    kick_hit = AudioFrame(
        timestamp=0.0,
        rms=0.8,
        peak=0.95,
        bands={"kick": BandSignal("kick", level=0.9, onset=True, onset_strength=0.95)},
        is_silent=False,
    )
    # Impact frame: inner hub LEDs (0..7 of fan 1) light up in Hot Pink; outer halo not yet hit.
    f0 = ripple.render(0.01, kick_hit, topo)
    assert any(led in f0 and f0[led].color == pink for led in range(0, 8))
    assert not any(led in f0 for led in range(8, 24))

    # Mid-propagation frame (~180ms later): Cyan wave sweeps outer halo sparsely, leaving hub & untouched outer LEDs transparent.
    f_mid = ripple.render(0.18, AudioFrame.silent(timestamp=0.19), topo)
    outer_lit = [led for led in range(8, 24) if led in f_mid]
    assert 0 < len(outer_lit) < 16  # sparse! lets Sub-Bass shine through untouched LEDs
    assert {f_mid[led].color for led in outer_lit} == {cyan}

    # Verify full preset composite never shuts off the Royal Purple Sub-Bass bed
    preset = PresetStore(REPO_PRESETS_DIR).load("canonical-drop")
    comp = ZeroBleedCompositor(preset)
    comp.render(0.01, kick_hit, topo)
    frame_mid = comp.render(0.18, AudioFrame.silent(timestamp=0.19), topo)
    assert "purple_bass_bed" in frame_mid.winning_layers
    assert "kick_center_drop" in frame_mid.winning_layers
    for px in frame_mid.led_colors:
        assert any(
            _matches_base(px, c, gamma=preset.gamma)
            for c in (purple, pink, cyan, RgbColor.from_hex("#FFB800"))
        )


def test_audio_bubbles_expand_and_pop_with_zero_bleed() -> None:
    topo = create_multi_halo2_topology(fan_count=6)
    cyan = RgbColor.from_hex("#00E5FF")
    pink = RgbColor.from_hex("#FF1493")
    bubbles = AudioBubblesLayer(
        LayerSpec(
            id="b1",
            type="audio_bubbles",
            zone_id="all",
            band_id="kick",
            color=cyan,
            secondary_color=pink,
            params={"hollow": True, "scatter_fans": True, "seed": 7, "expand_speed": 1.2},
        )
    )
    hit = AudioFrame(
        timestamp=0.0,
        rms=0.85,
        peak=0.95,
        bands={"kick": BandSignal("kick", level=0.9, onset=True, onset_strength=0.9)},
        is_silent=False,
    )
    out0 = bubbles.render(0.02, hit, topo)
    assert bubbles.active_bubble_count >= 1
    assert len(out0) > 0
    assert {px.color for px in out0.values()}.issubset({cyan, pink})

    # Bubble expands smoothly then pops cleanly to empty after lifetime
    out_mid = bubbles.render(0.18, AudioFrame.silent(timestamp=0.2), topo)
    assert len(out_mid) > 0
    assert {px.color for px in out_mid.values()}.issubset({cyan, pink})

    out_done = bubbles.render(1.2, AudioFrame.silent(timestamp=1.4), topo)
    assert len(out_done) == 0
    assert bubbles.active_bubble_count == 0

    # Full Zero-Bleed Audio Bubbles preset renders pure canonical hues only
    preset = PresetStore(REPO_PRESETS_DIR).load("canonical-audio-bubbles")
    comp = ZeroBleedCompositor(preset)
    frame = comp.render(0.05, hit, topo)
    allowed = (
        RgbColor.from_hex("#7B1FFF"),
        cyan,
        pink,
        RgbColor.from_hex("#FFB800"),
    )
    for px in frame.led_colors:
        assert any(_matches_base(px, c, gamma=preset.gamma) for c in allowed)
