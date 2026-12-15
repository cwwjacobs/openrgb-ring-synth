"""Deterministic end-to-end and unit tests for RingSynthEngine (KSL-04)."""

from __future__ import annotations

import array
from dataclasses import replace
import math
from pathlib import Path
import shutil
import socket
import threading
import time

import pytest

from openrgb_ring_synth.audio.capture import CaptureConfig, PipeWireMonitorCapture
from openrgb_ring_synth.compositor.engine import apply_intensity_and_gamma
from openrgb_ring_synth.engine import EngineConflictError, EngineMode, RingSynthEngine
from openrgb_ring_synth.models import (
    BLACK,
    WHITE,
    BandConfig,
    BlendMode,
    LayerSpec,
    Preset,
    RgbColor,
    RingZone,
    Topology,
)
from openrgb_ring_synth.sdk.client import OpenRGBClient
from openrgb_ring_synth.sdk.mock_server import MockOpenRGBServer, make_default_asus_controller
from openrgb_ring_synth.topology.store import create_default_halo2_topology, load_topology

REPO_PRESETS_DIR = Path(__file__).resolve().parents[1] / "presets"


def _copy_starter_presets(dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    for src in REPO_PRESETS_DIR.glob("*.json"):
        shutil.copy2(src, dest / src.name)
    return dest


def _mono_to_stereo_pcm(samples: list[float]) -> bytes:
    interleaved = array.array("f")
    for s in samples:
        interleaved.append(s)
        interleaved.append(s)
    return interleaved.tobytes()


def _sine_samples(
    freq_hz: float,
    count: int,
    *,
    amplitude: float = 0.75,
    sample_rate: int = 48000,
    phase_offset: int = 0,
) -> list[float]:
    two_pi_f = 2.0 * math.pi * freq_hz / float(sample_rate)
    return [amplitude * math.sin(two_pi_f * (i + phase_offset)) for i in range(count)]


def _is_scaled_hue(actual: RgbColor, base: RgbColor, gamma: float) -> bool:
    """Return True if `actual` matches `apply_intensity_and_gamma(base, alpha, gamma)` for some alpha in [0, 1]."""
    if actual.is_black():
        return True
    # Any channel that is strictly zero in `base` MUST remain strictly zero in `actual`.
    for a_ch, b_ch in ((actual.r, base.r), (actual.g, base.g), (actual.b, base.b)):
        if b_ch == 0 and a_ch != 0:
            return False
    # Infer linear intensity from the dominant channel of `base` to avoid low-bit inverse-gamma noise.
    dom_actual, dom_base = max(
        ((actual.r, base.r), (actual.g, base.g), (actual.b, base.b)),
        key=lambda pair: pair[1],
    )
    if dom_base == 0:
        return actual.is_black()
    lin_dom = (dom_actual / 255.0) ** (1.0 / gamma)
    alpha = max(0.0, min(1.0, lin_dom / (dom_base / 255.0)))
    expected = apply_intensity_and_gamma(base, alpha, gamma)
    return (
        abs(actual.r - expected.r) <= 1
        and abs(actual.g - expected.g) <= 1
        and abs(actual.b - expected.b) <= 1
    )


def _wait_sdk_updates(server: MockOpenRGBServer, min_count: int) -> int:
    assert server.wait_for_updates(min_count, timeout=2.0), (
        f"Timed out waiting for MockOpenRGBServer update_count >= {min_count} (got {server.update_count})"
    )
    return server.update_count


def _find_free_localhost_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _PacedMemoryPcmStream:
    """Deterministic in-memory PCM stream feeding synthetic chunks to PipeWireMonitorCapture."""

    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = list(chunks)
        self._idx = 0
        self._closed = False

    def read(self, size: int) -> bytes:
        if self._closed or self._idx >= len(self._chunks):
            time.sleep(0.01)
            return b"\x00" * size
        chunk = self._chunks[self._idx]
        self._idx += 1
        return chunk

    def close(self) -> None:
        self._closed = True


def test_end_to_end_bass_impulse_and_hihat_zero_bleed_over_mock_sdk(tmp_path: Path) -> None:
    """Synthetic 50 Hz bass impulse + 10 kHz hi-hat -> PipeWireMonitorCapture -> RingSynthEngine -> MockOpenRGBServer."""
    presets_dir = _copy_starter_presets(tmp_path / "presets")
    topo = create_default_halo2_topology(total_leds=24)

    now = [100.0]

    def clock() -> float:
        return now[0]

    with MockOpenRGBServer(controllers=[make_default_asus_controller(addressable_leds=24)]) as server:
        sdk = OpenRGBClient(host="127.0.0.1", port=server.port, clock=clock)
        capture = PipeWireMonitorCapture(
            config=CaptureConfig(sample_rate=48000, channels=2, fft_size=2048, hop_size=512),
            clock=clock,
        )
        engine = RingSynthEngine(
            topology=topo,
            topology_path=tmp_path / "topology.json",
            presets_dir=presets_dir,
            initial_preset="ice-comet-bass-flash",
            audio_capture=capture,
            sdk_client=sdk,
            clock=clock,
        )
        capture._on_frame = engine.on_audio_frame  # wire onset latch for synchronous feed

        ice_color = RgbColor.from_hex("#38A6FF")
        neon_green = RgbColor.from_hex("#39FF14")
        gamma = engine.preset.gamma

        # 1. Warm up with quiet silence hops -> blue-ice comet orbits cleanly in Direct mode.
        silent_hop = _mono_to_stereo_pcm([0.0] * 512)
        expected_updates = 0
        for hop_i in range(8):
            now[0] += 512 / 48000.0
            capture.feed_pcm_bytes(silent_hop, timestamp=now[0])
            engine.step(1.0 / 60.0)
            expected_updates += 2 if hop_i == 0 else 1
            _wait_sdk_updates(server, expected_updates)

        assert server.get_active_mode(0) == 0  # Direct mode auto-selected!

        baseline_zone = server.get_zone_colors(0, 1)
        assert any(not c.is_black() for c in baseline_zone)
        for led in baseline_zone:
            assert _is_scaled_hue(led, ice_color, gamma), f"Unexpected baseline hue bleed: {led}"

        # 2. Inject crisp 50 Hz sub-bass impulse -> must trigger sub_bass onset & neon-green flash!
        bass_triggered = False
        green_seen_on_tcp = False
        offset = 0
        for _ in range(10):
            hop_samples = _sine_samples(50.0, 512, amplitude=0.85, phase_offset=offset)
            offset += 512
            now[0] += 512 / 48000.0
            emitted = capture.feed_pcm_bytes(_mono_to_stereo_pcm(hop_samples), timestamp=now[0])
            if any(f.band("sub_bass").onset for f in emitted):
                bass_triggered = True
            frame = engine.step(1.0 / 60.0)
            expected_updates += 1
            _wait_sdk_updates(server, expected_updates)
            tcp_colors = server.get_zone_colors(0, 1)
            assert len(tcp_colors) == 24
            assert tuple(frame.led_colors) == tcp_colors
            # Zero cross-hue bleed invariant verified directly on TCP bytes received by OpenRGB!
            for led in tcp_colors:
                ok_ice = _is_scaled_hue(led, ice_color, gamma)
                ok_green = _is_scaled_hue(led, neon_green, gamma)
                assert ok_ice or ok_green, f"Cross-hue bleed detected on TCP wire: {led}"
            if all(not c.is_black() and _is_scaled_hue(c, neon_green, gamma) for c in tcp_colors):
                green_seen_on_tcp = True

        assert bass_triggered, "50 Hz sub-bass impulse did not fire sub_bass onset"
        assert green_seen_on_tcp, "Neon-green bass flash never reached MockOpenRGBServer over TCP"

        # 3. Switch to ring-split-halo & inject 10 kHz hi-hat burst -> inner stays blue-ice, outer gets ice-white sparkles!
        engine.activate_preset("ring-split-halo")
        # Make sparkle deterministic for verification
        engine.update_layer("halo_highs_sparkle", {"params": {"seed": 42, "density": 0.5}})
        for _ in range(8):
            now[0] += 512 / 48000.0
            capture.feed_pcm_bytes(silent_hop, timestamp=now[0])
            engine.step(1.0 / 60.0)
            expected_updates += 1
            _wait_sdk_updates(server, expected_updates)

        hihat_white = RgbColor.from_hex("#E6F7FF")
        highs_detected = False
        sparkle_seen_on_outer = False
        hi_offset = 0
        for _ in range(10):
            hop_samples = _sine_samples(10000.0, 512, amplitude=0.85, phase_offset=hi_offset)
            hi_offset += 512
            now[0] += 512 / 48000.0
            emitted = capture.feed_pcm_bytes(_mono_to_stereo_pcm(hop_samples), timestamp=now[0])
            if any(f.band("highs").level > 0.25 for f in emitted):
                highs_detected = True
            frame = engine.step(1.0 / 60.0)
            expected_updates += 1
            _wait_sdk_updates(server, expected_updates)
            tcp_colors = server.get_zone_colors(0, 1)
            # Inner ring (0..7) must remain strictly pure blue-ice (never polluted by outer ring).
            for led in tcp_colors[:8]:
                assert _is_scaled_hue(led, ice_color, gamma)
            # Outer ring (8..23) shows crisp hi-hat sparkles in locked #E6F7FF.
            if any(winner == "halo_highs_sparkle" for winner in frame.winning_layers[8:]):
                sparkle_seen_on_outer = True
                for idx in range(8, 24):
                    if frame.winning_layers[idx] == "halo_highs_sparkle":
                        assert _is_scaled_hue(tcp_colors[idx], hihat_white, gamma)

        assert highs_detected, "10 kHz hi-hat burst did not register in highs band"
        assert sparkle_seen_on_outer, "10 kHz hi-hat sparkle did not appear on outer_ring"

        sdk.disconnect()


def test_offline_sdk_preview_mode_and_automatic_reconnect_recovery(tmp_path: Path) -> None:
    """Engine runs smoothly in preview mode when SDK is offline and auto-recovers when SDK appears/restarts."""
    presets_dir = _copy_starter_presets(tmp_path / "presets")
    topo = create_default_halo2_topology(total_leds=24)
    closed_port = _find_free_localhost_port()

    now = [10.0]

    def clock() -> float:
        return now[0]

    sdk = OpenRGBClient(
        host="127.0.0.1",
        port=closed_port,
        connect_timeout=0.1,
        reconnect_initial_delay=0.05,
        reconnect_max_delay=0.2,
        clock=clock,
    )
    engine = RingSynthEngine(
        topology=topo,
        topology_path=tmp_path / "topology.json",
        presets_dir=presets_dir,
        initial_preset="ice-comet-bass-flash",
        enable_audio=False,
        sdk_client=sdk,
        clock=clock,
    )

    # SDK is offline -> preview still renders live blue-ice comet cleanly with zero exceptions.
    frame1 = engine.step(1.0 / 60.0)
    assert any(not c.is_black() for c in frame1.preview_colors)
    state_offline = engine.get_state()
    assert state_offline["sdk"]["connected"] is False
    assert state_offline["sdk"]["state"] == "offline"

    # Bring MockOpenRGBServer online on that exact port and advance clock past backoff.
    with MockOpenRGBServer(
        host="127.0.0.1",
        port=closed_port,
        controllers=[make_default_asus_controller(addressable_leds=24)],
    ) as server:
        now[0] += 0.5
        frame2 = engine.step(1.0 / 60.0)
        _wait_sdk_updates(server, 2)  # Direct mode switch + zone LED frame
        assert engine.get_state()["sdk"]["connected"] is True
        assert server.get_active_mode(0) == 0
        assert server.get_zone_colors(0, 1) == tuple(frame2.led_colors)

        # Simulate abrupt OpenRGB SDK restart / socket drop.
        server.drop_all_clients()
        time.sleep(0.05)
        now[0] += 0.01
        engine.step(1.0 / 60.0)  # detects drop cleanly without raising

        # Advance past reconnect backoff -> recovers automatically & pushes fresh frame!
        updates_before = server.update_count
        now[0] += 0.5
        frame3 = engine.step(1.0 / 60.0)
        _wait_sdk_updates(server, updates_before + 1)
        assert engine.get_state()["sdk"]["connected"] is True
        assert server.get_zone_colors(0, 1) == tuple(frame3.led_colors)

    sdk.disconnect()


def test_mapper_mode_probes_topology_save_and_resume_live(tmp_path: Path) -> None:
    """Interactive Mapper mode probes single LED, range, indices, ring on preview + SDK, saves topology, resumes LIVE."""
    presets_dir = _copy_starter_presets(tmp_path / "presets")
    topo_path = tmp_path / "runtime" / "topology.json"
    topo = create_default_halo2_topology(total_leds=24)

    with MockOpenRGBServer(controllers=[make_default_asus_controller(addressable_leds=24)]) as server:
        sdk = OpenRGBClient(host="127.0.0.1", port=server.port)
        engine = RingSynthEngine(
            topology=topo,
            topology_path=topo_path,
            presets_dir=presets_dir,
            enable_audio=False,
            sdk_client=sdk,
        )

        # 1. Single LED probe enters MAPPER mode and lights exact LED 5 on preview and SDK.
        res_single = engine.probe_mapper(mode="single", led_index=5, color="#FF00AA")
        updates = _wait_sdk_updates(server, 2)  # Direct mode switch + probe frame
        assert engine.mode is EngineMode.MAPPER
        assert res_single["highlighted_indices"] == [5]
        assert res_single["sdk_pushed"] is True
        assert res_single["preview_colors"][5] == "#FF00AA"
        assert res_single["preview_colors"][0] == "#000000"
        zone = server.get_zone_colors(0, 1)
        assert zone[5] == RgbColor(255, 0, 170)
        assert all(zone[i] == BLACK for i in range(24) if i != 5)

        # Calling step() while in MAPPER mode keeps animation paused and preserves probe buffer.
        paused_frame = engine.step(0.1)
        assert paused_frame.preview_colors[5] == RgbColor(255, 0, 170)

        # 2. Range probe (inclusive [8..15]).
        res_range = engine.probe_mapper(mode="range", start_index=8, end_index=15, color="#00FF44")
        updates = _wait_sdk_updates(server, updates + 1)
        assert res_range["highlighted_indices"] == list(range(8, 16))
        zone = server.get_zone_colors(0, 1)
        assert all(zone[i] == RgbColor(0, 255, 68) for i in range(8, 16))
        assert all(zone[i] == BLACK for i in range(0, 8))

        # 3. Explicit indices probe.
        res_indices = engine.probe_mapper(mode="indices", indices=[0, 4, 12], color="#38A6FF")
        updates = _wait_sdk_updates(server, updates + 1)
        assert res_indices["highlighted_indices"] == [0, 4, 12]
        zone = server.get_zone_colors(0, 1)
        assert zone[0] == RgbColor(56, 166, 255)
        assert zone[4] == RgbColor(56, 166, 255)
        assert zone[12] == RgbColor(56, 166, 255)
        assert zone[1] == BLACK

        # 4. Saved ring probe ("inner_ring" = 0..7).
        res_ring = engine.probe_mapper(mode="ring", ring_id="inner_ring", color="#FFFFFF")
        updates = _wait_sdk_updates(server, updates + 1)
        assert res_ring["highlighted_indices"] == list(range(8))
        zone = server.get_zone_colors(0, 1)
        assert all(zone[i] == WHITE for i in range(8))
        assert all(zone[i] == BLACK for i in range(8, 24))

        # 5. Clear probe blanks all LEDs.
        res_clear = engine.probe_mapper(mode="clear")
        updates = _wait_sdk_updates(server, updates + 1)
        assert res_clear["highlighted_indices"] == []
        assert all(c == BLACK for c in server.get_zone_colors(0, 1))

        # 6. Save customized topology atomically to disk.
        custom_topo = Topology(
            controller_name=topo.controller_name,
            zone_index=1,
            total_leds=24,
            name="Calibrated Halo2",
            rings=(
                RingZone(id="inner_ring", name="Calibrated Inner", led_indices=tuple(range(0, 8)), start_offset=2),
                RingZone(id="outer_ring", name="Calibrated Outer", led_indices=tuple(range(8, 24)), reverse=True),
            ),
        )
        saved = engine.set_topology(custom_topo, persist=True)
        assert topo_path.is_file()
        assert load_topology(topo_path) == saved

        # 7. Exit mapper mode returns cleanly to LIVE animation.
        engine.exit_mapper()
        assert engine.mode is EngineMode.LIVE
        live_frame = engine.step(1.0 / 60.0)
        _wait_sdk_updates(server, updates + 1)
        assert any(not c.is_black() for c in live_frame.preview_colors)
        assert server.get_zone_colors(0, 1) == tuple(live_frame.led_colors)

        sdk.disconnect()


def test_mapper_blocks_probe_paints_distinct_fan_colors_on_preview_and_sdk(tmp_path: Path) -> None:
    """"Find my fans" blocks probe paints each LED block a distinct color on preview + SDK."""
    presets_dir = _copy_starter_presets(tmp_path / "presets")
    topo = create_default_halo2_topology(total_leds=24)

    with MockOpenRGBServer(controllers=[make_default_asus_controller(addressable_leds=24)]) as server:
        sdk = OpenRGBClient(host="127.0.0.1", port=server.port)
        engine = RingSynthEngine(
            topology=topo,
            topology_path=tmp_path / "runtime" / "topology.json",
            presets_dir=presets_dir,
            enable_audio=False,
            sdk_client=sdk,
        )

        # Default palette: blocks of 8 -> red, green, blue.
        res = engine.probe_mapper(mode="blocks", block_size=8)
        _wait_sdk_updates(server, 2)  # Direct mode switch + probe frame
        assert engine.mode is EngineMode.MAPPER
        assert res["probe_kind"] == "blocks"
        assert res["block_size"] == 8
        assert res["block_colors"][:3] == ["#FF0000", "#00FF00", "#0000FF"]
        assert res["sdk_pushed"] is True
        assert res["preview_colors"][0:8] == ["#FF0000"] * 8
        assert res["preview_colors"][8:16] == ["#00FF00"] * 8
        assert res["preview_colors"][16:24] == ["#0000FF"] * 8
        zone = server.get_zone_colors(0, 1)
        assert zone[0] == RgbColor(255, 0, 0)
        assert zone[8] == RgbColor(0, 255, 0)
        assert zone[23] == RgbColor(0, 0, 255)

        # Custom colors cycle when blocks outnumber colors; animation stays paused.
        res2 = engine.probe_mapper(mode="blocks", block_size=6, block_colors=["#FFFFFF", "#000000"])
        assert res2["preview_colors"][0] == "#FFFFFF"
        assert res2["preview_colors"][6] == "#000000"
        assert res2["preview_colors"][12] == "#FFFFFF"
        paused = engine.step(0.1)
        assert paused.preview_colors[12] == WHITE

        for bad in (
            {"block_size": 0},
            {"block_size": 25},
            {"block_colors": []},
            {"block_colors": "#FF0000"},
        ):
            with pytest.raises(ValueError):
                engine.probe_mapper(mode="blocks", **bad)

        engine.exit_mapper()
        assert engine.mode is EngineMode.LIVE
        sdk.disconnect()


def test_sdk_max_fps_caps_live_pushes_latest_frame_wins(tmp_path: Path) -> None:
    """LIVE rendering at 60 fps pushes at most `sdk_max_fps` frames/s to OpenRGB (no backlog)."""
    presets_dir = _copy_starter_presets(tmp_path / "presets")
    topo = create_default_halo2_topology(total_leds=24)
    fake_now = [100.0]

    with MockOpenRGBServer(controllers=[make_default_asus_controller(addressable_leds=24)]) as server:
        sdk = OpenRGBClient(host="127.0.0.1", port=server.port)
        engine = RingSynthEngine(
            topology=topo,
            topology_path=tmp_path / "topology.json",
            presets_dir=presets_dir,
            enable_audio=False,
            sdk_client=sdk,
            clock=lambda: fake_now[0],
            sdk_max_fps=30.0,
        )
        # 60 render steps over one simulated second (1/60 s apart, +/-0.5 ms jitter).
        for i in range(60):
            fake_now[0] = 100.0 + i / 60.0 + (0.0005 if i % 2 else -0.0005)
            engine.step(1.0 / 60.0)
        pushed = engine.get_state()["sdk_frames_pushed"]
        assert 28 <= pushed <= 31, pushed

        # Without a cap every rendered frame is pushed.
        uncapped = RingSynthEngine(
            topology=topo,
            topology_path=tmp_path / "topology2.json",
            presets_dir=presets_dir,
            enable_audio=False,
            sdk_client=sdk,
            clock=lambda: fake_now[0],
        )
        for i in range(10):
            fake_now[0] = 200.0 + i / 60.0
            uncapped.step(1.0 / 60.0)
        assert uncapped.get_state()["sdk_frames_pushed"] == 10

        with pytest.raises(ValueError):
            RingSynthEngine(
                topology=topo,
                topology_path=tmp_path / "t3.json",
                presets_dir=presets_dir,
                enable_audio=False,
                enable_sdk=False,
                sdk_max_fps=0.0,
            )
        sdk.disconnect()


def test_telemetry_never_blocks_on_sdk_client_io_lock(tmp_path: Path) -> None:
    """A slow OpenRGB reply (client lock held across socket I/O) must not stall UI telemetry/state."""
    presets_dir = _copy_starter_presets(tmp_path / "presets")
    topo = create_default_halo2_topology(total_leds=24)

    with MockOpenRGBServer(controllers=[make_default_asus_controller(addressable_leds=24)]) as server:
        sdk = OpenRGBClient(host="127.0.0.1", port=server.port)
        engine = RingSynthEngine(
            topology=topo,
            topology_path=tmp_path / "topology.json",
            presets_dir=presets_dir,
            enable_audio=False,
            sdk_client=sdk,
        )
        engine.step(1.0 / 60.0)

        holding = threading.Event()
        release = threading.Event()

        def hold_client_lock() -> None:
            with sdk._lock:  # simulates a request blocked on a slow OpenRGB reply
                holding.set()
                release.wait(timeout=5.0)

        holder = threading.Thread(target=hold_client_lock, daemon=True)
        holder.start()
        assert holding.wait(timeout=2.0)
        try:
            started = time.monotonic()
            telemetry = engine.get_telemetry()
            state = engine.get_state()
            elapsed = time.monotonic() - started
            assert elapsed < 0.5, f"telemetry/state blocked {elapsed:.2f}s on SDK client lock"
            assert telemetry["sdk"]["connected"] is True
            assert state["sdk"]["enabled"] is True
        finally:
            release.set()
            holder.join(timeout=2.0)
        sdk.disconnect()


def test_engine_live_mutations_presets_layers_bands_and_clean_lifecycle(tmp_path: Path) -> None:
    """Verify blackout, brightness/gamma/fps, band sync, layer CRUD, preset CRUD, and zero leaked threads."""
    presets_dir = _copy_starter_presets(tmp_path / "presets")
    topo = create_default_halo2_topology(total_leds=24)

    with MockOpenRGBServer(controllers=[make_default_asus_controller(addressable_leds=24)]) as server:
        sdk = OpenRGBClient(host="127.0.0.1", port=server.port)
        capture = PipeWireMonitorCapture()
        engine = RingSynthEngine(
            topology=topo,
            topology_path=tmp_path / "topology.json",
            presets_dir=presets_dir,
            initial_preset="ice-comet-bass-flash",
            audio_capture=capture,
            sdk_client=sdk,
        )

        # Global engine controls & atomic validation
        engine.apply_engine_patch({"master_brightness": 0.75, "gamma": 1.8, "fps": 45})
        assert engine.preset.master_brightness == pytest.approx(0.75)
        assert engine.preset.gamma == pytest.approx(1.8)
        assert engine.preset.fps == 45

        with pytest.raises(ValueError):
            engine.apply_engine_patch({"fps": 90, "gamma": 9.9})
        assert engine.preset.fps == 45  # atomic: rejected before mutating fps

        # Blackout pushes immediate all-black frame
        engine.step(1.0 / 60.0)
        updates = _wait_sdk_updates(server, 2)  # Direct mode switch + frame
        assert any(not c.is_black() for c in server.get_zone_colors(0, 1))
        engine.set_blackout(True)
        _wait_sdk_updates(server, updates + 1)
        assert all(c == BLACK for c in server.get_zone_colors(0, 1))
        assert engine.get_telemetry()["blackout"] is True
        engine.set_blackout(False)

        # Band patch synchronizes directly to audio analyzer
        patched_band = engine.patch_band("sub_bass", {"high_hz": 85.0, "gain": 1.4})
        assert patched_band.high_hz == pytest.approx(85.0)
        assert patched_band.gain == pytest.approx(1.4)
        assert capture.analyzer.bands[0].high_hz == pytest.approx(85.0)

        # Layer CRUD: add, patch, reorder, conflict guard, remove
        added = engine.add_layer({"type": "solid", "zone_id": "inner_ring", "color": "#FF2200", "brightness_cap": 0.6})
        assert added.id == "solid_1"
        assert len(engine.preset.layers) == 3

        with pytest.raises(EngineConflictError):
            engine.add_layer({"id": "solid_1", "type": "solid"})

        updated_layer = engine.update_layer("solid_1", {"color": "#00FFAA", "params": {"audio_reactivity": 0.5}})
        assert updated_layer.color == RgbColor.from_hex("#00FFAA")
        assert updated_layer.params["audio_reactivity"] == pytest.approx(0.5)

        ids = [layer.id for layer in engine.preset.layers]
        reversed_ids = list(reversed(ids))
        engine.reorder_layers(reversed_ids)
        assert [layer.id for layer in engine.preset.layers] == reversed_ids

        with pytest.raises(ValueError):
            engine.reorder_layers(["solid_1"])

        engine.remove_layer("solid_1")
        assert len(engine.preset.layers) == 2

        # Preset CRUD: save, duplicate, conflict, import, delete
        cloned = engine.duplicate_preset(
            "ice-comet-bass-flash",
            "custom-test-preset",
            new_name="Custom Test",
            activate=True,
        )
        assert cloned.id == "custom-test-preset"
        assert engine.preset.id == "custom-test-preset"

        with pytest.raises(EngineConflictError):
            engine.duplicate_preset("ice-comet-bass-flash", "custom-test-preset", overwrite=False)

        imported_dict = replace(cloned, id="imported-preset", name="Imported").to_dict()
        imported = engine.import_preset(imported_dict, overwrite=False, activate=False)
        assert imported.id == "imported-preset"
        assert engine.preset_store.exists("imported-preset")

        assert engine.delete_preset("imported-preset") is True
        assert not engine.preset_store.exists("imported-preset")

        sdk.disconnect()


def test_engine_background_loop_with_injected_audio_stream_factory(tmp_path: Path) -> None:
    """Verify full threaded engine + PipeWireMonitorCapture stream_factory lifecycle with zero leaked threads."""
    presets_dir = _copy_starter_presets(tmp_path / "presets")
    chunks = [_mono_to_stereo_pcm(_sine_samples(55.0, 512, amplitude=0.6)) for _ in range(4)]

    def fake_factory(_cmd: tuple[str, ...]) -> _PacedMemoryPcmStream:
        return _PacedMemoryPcmStream(chunks)

    before_names = {t.name for t in threading.enumerate()}
    with RingSynthEngine(
        topology=create_default_halo2_topology(total_leds=24),
        topology_path=tmp_path / "topology.json",
        presets_dir=presets_dir,
        enable_audio=True,
        audio_stream_factory=fake_factory,
        enable_sdk=False,
    ) as engine:
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            state = engine.get_state()
            if state["frames_rendered"] >= 3 and state["audio"]["frames_processed"] >= 1:
                break
            time.sleep(0.02)
        state = engine.get_state()
        assert state["running"] is True
        assert state["frames_rendered"] >= 3
        assert state["audio"]["frames_processed"] >= 1

    after_names = {t.name for t in threading.enumerate()}
    leaked = [
        name
        for name in (after_names - before_names)
        if name.startswith("openrgb-ring-synth-")
    ]
    assert leaked == [], f"Leaked engine/audio threads: {leaked}"


def test_stale_inflight_live_frame_never_overwrites_mapper_probe_or_blackout(tmp_path: Path) -> None:
    """Regression KSL04-S1: stale LIVE push paused before _push_frame_to_sdk never overwrites MAPPER or BLACKOUT."""
    presets_dir = _copy_starter_presets(tmp_path / "presets")
    topo = create_default_halo2_topology(total_leds=24)

    with MockOpenRGBServer(controllers=[make_default_asus_controller(addressable_leds=24)]) as server:
        sdk = OpenRGBClient(host="127.0.0.1", port=server.port)
        engine = RingSynthEngine(
            topology=topo,
            topology_path=tmp_path / "topology.json",
            presets_dir=presets_dir,
            initial_preset="ice-comet-bass-flash",
            enable_audio=False,
            sdk_client=sdk,
        )

        # Warm up Direct mode & initial LIVE frame.
        engine.step(1.0 / 60.0)
        updates = _wait_sdk_updates(server, 2)
        assert any(not c.is_black() for c in server.get_zone_colors(0, 1))

        original_push = engine._push_frame_to_sdk

        # --- Case A: LIVE step paused right before _push_frame_to_sdk while probe_mapper runs ---
        entered_push = threading.Event()
        release_push = threading.Event()
        push_results: list[bool] = []

        def paused_push(*args, **kwargs) -> bool:
            entered_push.set()
            assert release_push.wait(timeout=3.0)
            result = original_push(*args, **kwargs)
            push_results.append(result)
            return result

        engine._push_frame_to_sdk = paused_push  # type: ignore[method-assign]
        t_live = threading.Thread(target=lambda: engine.step(1.0 / 60.0), daemon=True)
        t_live.start()
        assert entered_push.wait(timeout=2.0)

        # Concurrently enter MAPPER and light LED 5 in #FF00AA.
        probe_res = engine.probe_mapper(mode="single", led_index=5, color="#FF00AA")
        updates = _wait_sdk_updates(server, updates + 1)
        assert probe_res["sdk_pushed"] is True
        assert server.get_zone_colors(0, 1)[5] == RgbColor(255, 0, 170)

        pushed_before = engine.get_state()["sdk_frames_pushed"]
        release_push.set()
        t_live.join(timeout=2.0)
        assert not t_live.is_alive()

        # Stale LIVE frame must be dropped; hardware stays strictly on MAPPER probe!
        assert push_results == [False]
        assert engine.get_state()["sdk_frames_pushed"] == pushed_before
        assert server.update_count == updates
        zone = server.get_zone_colors(0, 1)
        assert zone[5] == RgbColor(255, 0, 170)
        assert all(zone[i] == BLACK for i in range(24) if i != 5)

        # --- Case B: LIVE step paused right before _push_frame_to_sdk while set_blackout(True) runs ---
        engine._push_frame_to_sdk = original_push  # type: ignore[method-assign]
        engine.exit_mapper()
        engine.step(1.0 / 60.0)
        updates = _wait_sdk_updates(server, updates + 1)
        assert any(not c.is_black() for c in server.get_zone_colors(0, 1))

        entered_push.clear()
        release_push.clear()
        push_results.clear()
        engine._push_frame_to_sdk = paused_push  # type: ignore[method-assign]

        t_live2 = threading.Thread(target=lambda: engine.step(1.0 / 60.0), daemon=True)
        t_live2.start()
        assert entered_push.wait(timeout=2.0)

        engine.set_blackout(True)
        updates = _wait_sdk_updates(server, updates + 1)
        assert all(c == BLACK for c in server.get_zone_colors(0, 1))

        release_push.set()
        t_live2.join(timeout=2.0)
        assert not t_live2.is_alive()

        assert push_results == [False]
        assert server.update_count == updates
        assert all(c == BLACK for c in server.get_zone_colors(0, 1))

        sdk.disconnect()
