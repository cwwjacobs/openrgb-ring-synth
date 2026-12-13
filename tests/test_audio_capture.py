"""Deterministic offline tests for read-only PipeWire sink monitor capture."""

from __future__ import annotations

import math
import os
import struct
import sys
import threading
import time

import pytest

from openrgb_ring_synth.audio import (
    DEFAULT_MONITOR_DEVICE,
    CaptureConfig,
    CaptureState,
    PipeWireMonitorCapture,
    SubprocessPcmStream,
    build_parec_command,
    decode_pcm_float32_to_mono,
    validate_monitor_device,
)
from openrgb_ring_synth.models import AudioFrame, BandConfig


def _pack_stereo_sine(
    freq_hz: float,
    num_frames: int,
    *,
    sample_rate: int = 48000,
    left_amp: float = 0.6,
    right_amp: float = 0.6,
    start_sample: int = 0,
) -> bytes:
    omega = 2.0 * math.pi * freq_hz / sample_rate
    values: list[float] = []
    for idx in range(start_sample, start_sample + num_frames):
        s = math.sin(omega * idx)
        values.append(left_amp * s)
        values.append(right_amp * s)
    return struct.pack(f"<{len(values)}f", *values)


class _ScriptedPcmStream:
    """Deterministic in-memory PCM stream test double with optional EOF/error/wait hooks."""

    def __init__(
        self,
        chunks: list[bytes | Exception],
        *,
        block_after_chunks: bool = False,
        idle_polls_before_data: int = 0,
    ) -> None:
        self._chunks = list(chunks)
        self._block_after_chunks = block_after_chunks
        self._idle_polls_remaining = idle_polls_before_data
        self._unblock = threading.Event()
        self.closed = False
        self.interrupted = False
        self.read_calls = 0

    def wait_readable(self, timeout_s: float) -> bool:
        if self.closed or self.interrupted:
            return True
        if self._idle_polls_remaining > 0:
            self._idle_polls_remaining -= 1
            time.sleep(min(timeout_s, 0.005))
            return False
        if not self._chunks and self._block_after_chunks:
            self._unblock.wait(timeout=timeout_s)
            return self.closed or self.interrupted
        return True

    def read(self, size: int) -> bytes:
        self.read_calls += 1
        if self.closed or self.interrupted:
            return b""
        if not self._chunks:
            if self._block_after_chunks:
                self._unblock.wait(timeout=1.0)
            return b""
        item = self._chunks.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def interrupt(self) -> None:
        self.interrupted = True
        self._unblock.set()

    def close(self) -> None:
        self.closed = True
        self._unblock.set()


class TestMonitorOnlySafetyInvariant:
    @pytest.mark.parametrize(
        "valid_device",
        [
            DEFAULT_MONITOR_DEVICE,
            "alsa_output.pci-0000_0c_00.6.iec958-stereo.monitor",
            "bluez_output.AA_BB_CC_DD_EE_FF.a2dp-sink.monitor",
        ],
    )
    def test_accepts_default_and_explicit_sink_monitors(self, valid_device: str) -> None:
        assert validate_monitor_device(valid_device) == valid_device

    @pytest.mark.parametrize(
        "forbidden_device",
        [
            "",
            "   ",
            "@DEFAULT_SOURCE@",
            "@DEFAULT_SINK@",
            "alsa_input.pci-0000_0c_00.6.analog-stereo",
            "bluez_input.AA_BB_CC_DD_EE_FF.headset",
            "alsa_input.pci-0000_0c_00.6.analog-stereo.monitor",
            "bluez_input.88_0E_85_58_59_F6.headset.monitor",
            "input.mic.monitor",
            "ALSA_INPUT.mic.monitor",
            ".monitor",
            "@DEFAULT_SOURCE@.monitor",
            "--device=@DEFAULT_SOURCE@",
            "alsa_output.foo.monitor --device=@DEFAULT_SOURCE@",
            "alsa_output.foo.monitor\n",
            "alsa_output.foo\x7f.monitor",
            "alsa_output.foo\x85.monitor",
        ],
    )
    def test_rejects_microphones_empty_and_injected_devices(self, forbidden_device: str) -> None:
        with pytest.raises(ValueError):
            validate_monitor_device(forbidden_device)
        with pytest.raises(ValueError):
            build_parec_command(device=forbidden_device)
        with pytest.raises(ValueError):
            CaptureConfig(device=forbidden_device)

    def test_rejects_non_string_device(self) -> None:
        with pytest.raises(TypeError):
            validate_monitor_device(None)  # type: ignore[arg-type]

    def test_build_parec_command_strictly_targets_monitor_48k_float32(self) -> None:
        cmd = build_parec_command()
        assert cmd[0] == "parec"
        assert "--raw" in cmd
        assert "--format=float32le" in cmd
        assert "--rate=48000" in cmd
        assert "--channels=2" in cmd
        assert "--device=@DEFAULT_MONITOR@" in cmd
        assert "--latency-msec=15" in cmd
        assert all("@DEFAULT_SOURCE@" not in arg for arg in cmd)
        assert all("alsa_input" not in arg for arg in cmd)

    def test_capture_config_rejects_invalid_parameters(self) -> None:
        with pytest.raises(ValueError):
            CaptureConfig(channels=4)
        with pytest.raises(ValueError):
            CaptureConfig(fft_size=1000)
        with pytest.raises(ValueError):
            CaptureConfig(fft_size=1024, hop_size=2048)
        with pytest.raises(ValueError):
            CaptureConfig(reconnect_initial_delay_s=2.0, reconnect_max_delay_s=1.0)
        with pytest.raises(ValueError):
            CaptureConfig(client_name="--evil")
        with pytest.raises(ValueError):
            CaptureConfig(client_name="client\x7fname")
        with pytest.raises(ValueError):
            CaptureConfig(max_sample_amplitude=0.0)
        with pytest.raises(ValueError):
            CaptureConfig(max_sample_amplitude=float("inf"))

    @pytest.mark.parametrize(
        "bad_executable",
        [
            "",
            "   ",
            " parec",
            "parec ",
            "-parec",
            "--evil",
            "parec\nfoo",
            "parec\x00foo",
            "parec\x7f",
            "parec --device=@DEFAULT_SOURCE@",
        ],
    )
    def test_rejects_invalid_executable_tokens(self, bad_executable: str) -> None:
        with pytest.raises(ValueError):
            build_parec_command(executable=bad_executable)
        with pytest.raises(ValueError):
            CaptureConfig(executable=bad_executable)


class TestPcmDecodingAndSynchronousPipeline:
    def test_decode_stereo_and_mono_float32_and_sanitize_non_finite(self) -> None:
        stereo = struct.pack(
            "<8f",
            0.2,
            0.6,  # avg 0.4
            -0.5,
            0.5,  # avg 0.0
            float("nan"),
            0.8,  # sanitized -> 0.4
            float("inf"),
            float("-inf"),  # sanitized -> 0.0
        )
        mono = decode_pcm_float32_to_mono(stereo, channels=2)
        assert len(mono) == 4
        assert mono[0] == pytest.approx(0.4, abs=1e-6)
        assert mono[1] == pytest.approx(0.0, abs=1e-6)
        assert mono[2] == pytest.approx(0.4, abs=1e-6)
        assert mono[3] == pytest.approx(0.0, abs=1e-6)

        single = struct.pack("<3f", 0.25, float("nan"), -0.75)
        decoded_single = decode_pcm_float32_to_mono(single, channels=1)
        assert decoded_single == pytest.approx([0.25, 0.0, -0.75], abs=1e-6)

        with pytest.raises(ValueError):
            decode_pcm_float32_to_mono(b"\x00\x01\x02", channels=2)

    def test_decode_clamps_extreme_float32_amplitudes(self) -> None:
        extreme_stereo = struct.pack(
            "<8f",
            1e20,
            1e20,
            -1e20,
            -1e20,
            3.4e38,
            -3.4e38,
            3.4e38,
            3.4e38,
        )
        mono = decode_pcm_float32_to_mono(extreme_stereo, channels=2, max_amplitude=16.0)
        assert mono == pytest.approx([16.0, -16.0, 0.0, 16.0], abs=1e-6)

        extreme_mono = struct.pack("<3f", 3.4e38, -3.4e38, 0.5)
        decoded_mono = decode_pcm_float32_to_mono(extreme_mono, channels=1, max_amplitude=16.0)
        assert decoded_mono == pytest.approx([16.0, -16.0, 0.5], abs=1e-6)

    def test_feed_pcm_bytes_recovers_within_1s_after_3_4e38_glitch_hop(self) -> None:
        capture = PipeWireMonitorCapture(
            CaptureConfig(sample_rate=48000, channels=2, fft_size=2048, hop_size=512)
        )
        # Inject one 512-sample stereo hop of extreme valid float32le 3.4e38 glitch
        glitch = struct.pack("<1024f", *([3.4e38, -1e20] * 512))
        glitch_frames = capture.feed_pcm_bytes(glitch, timestamp=0.0)
        assert len(glitch_frames) == 1
        assert math.isfinite(glitch_frames[0].band("kick").raw_energy)

        # Flush ring buffer with brief silence (~200 ms), then feed clean 120 Hz sine (amp=0.7)
        silence_hop = b"\x00" * (512 * 8)
        t = 0.02
        for _ in range(10):  # 200 ms silence
            capture.feed_pcm_bytes(silence_hop, timestamp=t)
            t += 0.02

        # Feed clean 120 Hz audio up to t = 0.80 s (< 1.0 s total since glitch)
        sample_cursor = 0
        saw_onset = False
        last_frame: AudioFrame | None = None
        for _ in range(30):  # 0.22 s .. 0.80 s
            hop_pcm = _pack_stereo_sine(
                120.0, 512, left_amp=0.7, right_amp=0.7, start_sample=sample_cursor
            )
            sample_cursor += 512
            emitted = capture.feed_pcm_bytes(hop_pcm, timestamp=t)
            assert len(emitted) == 1
            last_frame = emitted[0]
            if last_frame.band("kick").onset:
                saw_onset = True
            t += 0.02

        assert last_frame is not None
        assert saw_onset is True, "Kick onset failed to recover within < 1.0 s after 3.4e38 glitch"
        assert last_frame.band("kick").level > 0.65
        assert last_frame.band("kick").raw_energy == pytest.approx(0.7 / math.sqrt(2.0), rel=0.1)

    def test_feed_pcm_bytes_handles_arbitrary_byte_chunk_boundaries(self) -> None:
        capture = PipeWireMonitorCapture(
            CaptureConfig(sample_rate=48000, channels=2, fft_size=2048, hop_size=512)
        )
        pcm = _pack_stereo_sine(120.0, 2048, left_amp=0.8, right_amp=0.8)

        # Feed in awkward unaligned prime-sized byte fragments (317 bytes each)
        frames: list[AudioFrame] = []
        t = 0.0
        for offset in range(0, len(pcm), 317):
            part = pcm[offset : offset + 317]
            emitted = capture.feed_pcm_bytes(part, timestamp=t)
            frames.extend(emitted)
            t += 0.005

        assert len(frames) == 4  # 2048 samples / 512 hop_size
        final = capture.latest_frame()
        assert final.sequence == frames[-1].sequence == 3
        assert final.source_connected is True
        assert final.band("kick").raw_energy > 0.45
        assert final.band("kick").level > 0.8
        assert final.band("highs").level < 0.05


class TestThreadedCaptureLifecycleAndRecovery:
    def test_mock_stream_lifecycle_context_manager_and_update_bands(self) -> None:
        pcm_hi = _pack_stereo_sine(10000.0, 2048, left_amp=0.7, right_amp=0.7)
        stream = _ScriptedPcmStream([pcm_hi], block_after_chunks=True)
        seen_cmds: list[tuple[str, ...]] = []
        received: list[AudioFrame] = []
        got_frames = threading.Event()

        def factory(cmd: tuple[str, ...]) -> _ScriptedPcmStream:
            seen_cmds.append(cmd)
            return stream

        def on_frame(frame: AudioFrame) -> None:
            received.append(frame)
            if len(received) >= 4:
                got_frames.set()

        cfg = CaptureConfig(
            sample_rate=48000,
            channels=2,
            fft_size=2048,
            hop_size=512,
            read_timeout_s=0.01,
        )
        with PipeWireMonitorCapture(cfg, stream_factory=factory, on_frame=on_frame) as cap:
            assert got_frames.wait(timeout=2.0), "Timed out waiting for mock PCM frames"
            stats = cap.stats()
            assert stats.state == CaptureState.RUNNING
            assert stats.is_running is True
            assert stats.frames_processed >= 4
            assert stats.reconnect_count == 0
            assert cap.latest_frame().band("highs").level > 0.8

            # Runtime band mutation while live
            cap.update_bands(
                (BandConfig(id="bright", name="Bright", low_hz=8000.0, high_hz=15000.0),)
            )
            frames_after = cap.feed_pcm_bytes(
                _pack_stereo_sine(10000.0, 512, left_amp=0.7, right_amp=0.7), timestamp=1.0
            )
            assert frames_after and set(frames_after[-1].bands.keys()) == {"bright"}

        # Context manager exit must cleanly stop and close stream
        assert stream.closed is True
        assert cap.stats().state == CaptureState.STOPPED
        assert cap.stats().is_running is False
        assert len(seen_cmds) == 1
        assert "--device=@DEFAULT_MONITOR@" in seen_cmds[0]

    def test_restart_clears_prior_ring_and_residual_state(self) -> None:
        loud_sub = _pack_stereo_sine(50.0, 2048, left_amp=0.8, right_amp=0.8)
        silence = b"\x00" * (512 * 8)
        cycle = 0
        got_cycle1 = threading.Event()
        got_cycle2 = threading.Event()

        def factory(_cmd: tuple[str, ...]) -> _ScriptedPcmStream:
            nonlocal cycle
            cycle += 1
            if cycle == 1:
                return _ScriptedPcmStream([loud_sub + b"\x01\x02\x03"], block_after_chunks=True)
            return _ScriptedPcmStream([silence], block_after_chunks=True)

        def on_frame(frame: AudioFrame) -> None:
            if cycle == 1 and frame.band("sub_bass").level > 0.5:
                got_cycle1.set()
            elif cycle == 2 and frame.is_silent:
                got_cycle2.set()

        cap = PipeWireMonitorCapture(
            CaptureConfig(read_timeout_s=0.01),
            stream_factory=factory,
            on_frame=on_frame,
        )
        cap.start()
        assert got_cycle1.wait(timeout=2.0)
        cap.stop()

        # Restart must discard the leftover 3-byte partial residual and loud ring history
        cap.start()
        assert got_cycle2.wait(timeout=2.0)
        latest = cap.latest_frame()
        assert latest.is_silent is True
        assert latest.band("sub_bass").level == 0.0
        cap.stop()

    def test_eof_and_spawn_error_trigger_backoff_and_clean_recovery(self) -> None:
        pcm_sub = _pack_stereo_sine(50.0, 2048, left_amp=0.8, right_amp=0.8)
        pcm_kick = _pack_stereo_sine(120.0, 2048, left_amp=0.8, right_amp=0.8)

        stream1 = _ScriptedPcmStream([pcm_sub])  # Delivers bytes, then hits EOF
        stream3 = _ScriptedPcmStream([])  # Immediate 0-byte EOF (must NOT reset backoff!)
        stream4 = _ScriptedPcmStream([pcm_kick], block_after_chunks=True)

        attempts = 0
        backoff_sleeps: list[float] = []
        observed: list[AudioFrame] = []
        recovered = threading.Event()

        def factory(cmd: tuple[str, ...]) -> _ScriptedPcmStream:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                return stream1
            if attempts == 2:
                raise OSError("PipeWire server restarting")
            if attempts == 3:
                return stream3
            return stream4

        def fake_sleep(delay: float) -> None:
            backoff_sleeps.append(delay)
            time.sleep(0.002)

        def on_frame(frame: AudioFrame) -> None:
            observed.append(frame)
            if frame.source_connected and frame.band("kick").raw_energy > 0.4:
                recovered.set()

        cfg = CaptureConfig(
            sample_rate=48000,
            channels=2,
            fft_size=2048,
            hop_size=512,
            reconnect_initial_delay_s=0.1,
            reconnect_max_delay_s=0.5,
            reconnect_backoff_factor=2.0,
            read_timeout_s=0.01,
        )
        with PipeWireMonitorCapture(
            cfg,
            stream_factory=factory,
            sleep_fn=fake_sleep,
            on_frame=on_frame,
        ) as cap:
            assert recovered.wait(timeout=3.0), "Capture failed to recover after EOF/error sequence"
            stats = cap.stats()
            assert stats.state == CaptureState.RUNNING
            assert stats.reconnect_count == 3
            assert stats.last_error is None
            assert cap.latest_frame().source_connected is True

        # Verify exponential backoff grew across consecutive failures (0.1 -> 0.2 -> 0.4)
        assert backoff_sleeps == pytest.approx([0.1, 0.2, 0.4], abs=1e-9)
        assert stream1.closed is True
        assert stream3.closed is True
        assert stream4.closed is True

        # Verify disconnected silent frames were emitted between stream1 and stream4 and sequences are monotonic
        assert any(not f.source_connected and f.is_silent for f in observed)
        sequences = [f.sequence for f in observed]
        assert sequences == sorted(sequences)
        assert len(set(sequences)) == len(sequences)

    def test_idle_stream_emits_silent_frames_and_faulty_callback_isolated(self) -> None:
        stream = _ScriptedPcmStream([], block_after_chunks=True, idle_polls_before_data=40)
        cb_calls = 0
        got_idle = threading.Event()

        def noisy_callback(frame: AudioFrame) -> None:
            nonlocal cb_calls
            cb_calls += 1
            if cb_calls >= 2:
                got_idle.set()
            if cb_calls == 1:
                raise RuntimeError("subscriber exploded")

        cfg = CaptureConfig(
            read_timeout_s=0.005,
            silence_emit_interval_s=0.01,
        )
        with PipeWireMonitorCapture(
            cfg,
            stream_factory=lambda _: stream,
            on_frame=noisy_callback,
        ) as cap:
            assert got_idle.wait(timeout=2.0), "Idle silence frames were not emitted"
            latest = cap.latest_frame()
            assert latest.is_silent is True
            assert latest.source_connected is True
            assert cap.stats().state == CaptureState.RUNNING

    def test_subprocess_pcm_stream_reads_and_reaps_without_zombies(self) -> None:
        # Benign local Python writer emitting continuous float32le silence (no PipeWire needed)
        writer_code = (
            "import sys, time\n"
            "chunk = b'\\x00' * 4096\n"
            "out = sys.stdout.buffer\n"
            "while True:\n"
            "    out.write(chunk)\n"
            "    out.flush()\n"
            "    time.sleep(0.005)\n"
        )
        spawned: list[SubprocessPcmStream] = []
        got_frame = threading.Event()

        def factory(_cmd: tuple[str, ...]) -> SubprocessPcmStream:
            proc_stream = SubprocessPcmStream([sys.executable, "-c", writer_code])
            spawned.append(proc_stream)
            return proc_stream

        with PipeWireMonitorCapture(
            CaptureConfig(read_timeout_s=0.02),
            stream_factory=factory,
            on_frame=lambda _: got_frame.set(),
        ) as cap:
            assert got_frame.wait(timeout=2.0), "Did not receive frame from SubprocessPcmStream"
            assert cap.latest_frame().is_silent is True
            assert cap.latest_frame().source_connected is True

        assert len(spawned) == 1
        pid = spawned[0].pid
        assert spawned[0].returncode is not None
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)

    def test_subprocess_stream_escalates_to_sigkill_if_sigterm_ignored(self) -> None:
        stubborn_code = (
            "import signal, time\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "while True:\n"
            "    time.sleep(0.1)\n"
        )
        stream = SubprocessPcmStream(
            [sys.executable, "-c", stubborn_code],
            terminate_timeout_s=0.08,
        )
        pid = stream.pid
        time.sleep(0.05)  # Give child time to install SIGTERM handler
        stream.close()
        assert stream.returncode is not None
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
