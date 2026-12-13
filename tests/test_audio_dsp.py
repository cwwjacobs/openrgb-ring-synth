"""Deterministic offline tests for pure-Python real FFT and multi-band onset DSP."""

from __future__ import annotations

import math
import statistics
import time

import pytest

from openrgb_ring_synth.audio.dsp import (
    AnalyzerConfig,
    MultiBandAnalyzer,
    RealFFT,
    SampleRingBuffer,
)
from openrgb_ring_synth.models import BandConfig


def _sine_wave(
    freq_hz: float,
    num_samples: int,
    *,
    sample_rate: int = 48000,
    amplitude: float = 1.0,
    phase: float = 0.0,
) -> list[float]:
    omega = 2.0 * math.pi * freq_hz / sample_rate
    return [amplitude * math.sin(omega * i + phase) for i in range(num_samples)]


def _direct_dft_positive_bins(samples: list[float], window: tuple[float, ...]) -> list[complex]:
    n = len(samples)
    windowed = [samples[i] * window[i] for i in range(n)]
    out: list[complex] = []
    for k in range(n // 2 + 1):
        acc = 0j
        ang_step = -2.0 * math.pi * k / n
        for idx, val in enumerate(windowed):
            ang = ang_step * idx
            acc += val * complex(math.cos(ang), math.sin(ang))
        out.append(acc)
    return out


class TestRealFFT:
    @pytest.mark.parametrize("size", [8, 16, 64, 256])
    @pytest.mark.parametrize("window", ["rect", "hann"])
    def test_rfft_and_magnitudes_match_direct_dft(self, size: int, window: str) -> None:
        fft = RealFFT(size, window=window)
        # Deterministic composite signal including DC, mid tones, and Nyquist alternation
        samples = [
            0.35
            + 0.7 * math.sin(2.0 * math.pi * 1.3 * i / size + 0.2)
            + 0.4 * math.cos(2.0 * math.pi * 3.0 * i / size)
            + 0.2 * ((-1.0) ** i)
            for i in range(size)
        ]

        expected = _direct_dft_positive_bins(samples, fft.window)
        actual_bins = fft.rfft(samples)
        actual_mags = fft.magnitudes(samples)

        assert len(actual_bins) == size // 2 + 1
        assert len(actual_mags) == size // 2 + 1
        for k, (got_c, exp_c) in enumerate(zip(actual_bins, expected)):
            assert abs(got_c - exp_c) < 1e-9, f"complex mismatch at bin {k}"
            assert abs(actual_mags[k] - abs(exp_c)) < 1e-9, f"mag mismatch at bin {k}"

    def test_validation_rejects_invalid_size_window_and_length(self) -> None:
        for bad_size in (0, 4, 7, 100, 2000, -16):
            with pytest.raises(ValueError):
                RealFFT(bad_size)
        with pytest.raises(TypeError):
            RealFFT(True)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            RealFFT(64, window="blackman")

        fft = RealFFT(64)
        with pytest.raises(ValueError):
            fft.magnitudes([0.0] * 32)
        with pytest.raises(ValueError):
            fft.rfft([0.0] * 65)

    def test_band_bin_range_partitions_and_edge_cases(self) -> None:
        fft = RealFFT(2048)
        sub = fft.band_bin_range(20.0, 75.0, 48000)
        kick = fft.band_bin_range(75.0, 180.0, 48000)
        mids = fft.band_bin_range(250.0, 2500.0, 48000)
        highs = fft.band_bin_range(5000.0, 16000.0, 48000)

        assert sub == (1, 3)
        assert kick == (4, 7)
        assert sub[1] < kick[0]  # Clean non-overlapping boundary
        assert mids == (11, 106)
        assert highs == (214, 682)

        # Narrow band strictly between two bin centers resolves to nearest bin
        narrow = fft.band_bin_range(100.0, 105.0, 48000)
        assert narrow[0] == narrow[1] >= 1

        # Band completely above Nyquist returns empty range
        above = fft.band_bin_range(25000.0, 30000.0, 48000)
        assert above[0] > above[1]

    def test_2048_point_fft_execution_under_5ms(self) -> None:
        fft = RealFFT(2048, window="hann")
        samples = _sine_wave(120.0, 2048, amplitude=0.6)
        # Warmup
        fft.magnitudes(samples)

        timings_ms: list[float] = []
        for _ in range(30):
            t0 = time.perf_counter()
            fft.magnitudes(samples)
            timings_ms.append((time.perf_counter() - t0) * 1000.0)

        median_ms = statistics.median(timings_ms)
        assert median_ms < 5.0, f"2048-pt FFT too slow: median {median_ms:.3f} ms >= 5.0 ms"


class TestSampleRingBuffer:
    def test_ring_buffer_windowing_and_clear(self) -> None:
        buf = SampleRingBuffer(4)
        assert buf.snapshot() == [0.0, 0.0, 0.0, 0.0]

        buf.extend([1.0, 2.0])
        assert buf.snapshot() == [0.0, 0.0, 1.0, 2.0]
        assert buf.samples_written == 2

        buf.extend([3.0, 4.0, 5.0])
        assert buf.snapshot() == [2.0, 3.0, 4.0, 5.0]
        assert buf.samples_written == 5

        buf.clear()
        assert buf.snapshot() == [0.0, 0.0, 0.0, 0.0]
        assert buf.samples_written == 0


class TestMultiBandAnalyzer:
    @pytest.mark.parametrize(
        ("freq_hz", "expected_band"),
        [
            (50.0, "sub_bass"),
            (120.0, "kick"),
            (1000.0, "mids"),
            (10000.0, "highs"),
            (14000.0, "highs"),
        ],
    )
    def test_pure_sine_tones_isolate_expected_band(self, freq_hz: float, expected_band: str) -> None:
        analyzer = MultiBandAnalyzer(sample_rate=48000, fft_size=2048)
        tone = _sine_wave(freq_hz, 2048, sample_rate=48000, amplitude=0.8)

        frame = analyzer.analyze(tone, timestamp=0.1)
        assert not frame.is_silent
        assert frame.sample_rate == 48000

        target = frame.band(expected_band)
        expected_rms = 0.8 / math.sqrt(2.0)
        assert target.raw_energy == pytest.approx(expected_rms, rel=0.08)
        assert target.level > 0.85

        for other_id, other in frame.bands.items():
            if other_id != expected_band:
                assert other.raw_energy < target.raw_energy * 0.05, (
                    f"Unexpected energy bleed from {freq_hz} Hz into {other_id}: {other.raw_energy}"
                )
                assert other.level < 0.05
                assert other.onset is False, f"Phantom cross-band onset in {other_id} from {freq_hz} Hz"

    def test_quiet_hihat_remains_detectable_during_loud_sub_bass(self) -> None:
        analyzer = MultiBandAnalyzer(sample_rate=48000, fft_size=2048)
        sub_only = _sine_wave(50.0, 2048, amplitude=0.8)
        quiet_hihat = _sine_wave(10000.0, 2048, amplitude=0.025)
        combined = [a + b for a, b in zip(sub_only, quiet_hihat)]

        # Establish steady loud sub-bass floor first
        for i in range(15):
            frame = analyzer.analyze(sub_only, timestamp=i * 0.02)
            assert frame.band("kick").level == 0.0
            assert frame.band("kick").onset is False

        # Quiet 10 kHz hi-hat enters while loud 50 Hz sub-bass continues
        hit = analyzer.analyze(combined, timestamp=0.30)
        assert hit.band("highs").raw_energy > 0.015
        assert hit.band("highs").level > 0.15
        assert hit.band("highs").onset is True
        assert hit.band("kick").onset is False

    def test_parseval_tonal_parity_between_sub_bass_and_highs(self) -> None:
        sub_analyzer = MultiBandAnalyzer(sample_rate=48000, fft_size=2048)
        hi_analyzer = MultiBandAnalyzer(sample_rate=48000, fft_size=2048)

        sub_frame = sub_analyzer.analyze(_sine_wave(50.0, 2048, amplitude=0.5), timestamp=0.0)
        hi_frame = hi_analyzer.analyze(_sine_wave(14000.0, 2048, amplitude=0.5), timestamp=0.0)

        assert hi_frame.band("highs").raw_energy == pytest.approx(
            sub_frame.band("sub_bass").raw_energy, rel=0.08
        )

    def test_pure_silence_yields_zero_levels_and_no_false_onsets(self) -> None:
        analyzer = MultiBandAnalyzer(sample_rate=48000, fft_size=2048)
        silence = [0.0] * 2048

        for idx in range(25):
            frame = analyzer.analyze(silence, timestamp=idx * 0.02)
            assert frame.is_silent is True
            assert frame.rms == 0.0
            assert frame.peak == 0.0
            assert frame.sequence == idx
            for sig in frame.bands.values():
                assert sig.raw_energy == 0.0
                assert sig.level == 0.0
                assert sig.flux == 0.0
                assert sig.onset is False
                assert sig.onset_strength == 0.0

    def test_kick_impulse_fires_crisp_one_frame_onset_and_respects_cooldown(self) -> None:
        analyzer = MultiBandAnalyzer(sample_rate=48000, fft_size=2048)
        floor = _sine_wave(120.0, 2048, amplitude=0.06)
        kick = _sine_wave(120.0, 2048, amplitude=0.75)

        t = 0.0
        dt = 0.02  # 20 ms steps (default kick cooldown is 80 ms)

        # Let rolling baseline settle on quiet steady floor
        floor_frames = []
        for _ in range(30):
            floor_frames.append(analyzer.analyze(floor, timestamp=t))
            t += dt

        # Steady floor after initial attack must not emit false onsets
        assert all(not f.band("kick").onset for f in floor_frames[2:])
        assert floor_frames[-1].band("kick").baseline > 0.03

        # Kick 1 hits and sustains for 3 frames -> must snap ONLY on frame 1
        k1_f1 = analyzer.analyze(kick, timestamp=t)
        t += dt
        k1_f2 = analyzer.analyze(kick, timestamp=t)
        t += dt
        k1_f3 = analyzer.analyze(kick, timestamp=t)
        t += dt

        assert k1_f1.band("kick").onset is True
        assert k1_f1.band("kick").onset_strength > 0.5
        assert k1_f2.band("kick").onset is False
        assert k1_f2.band("kick").onset_strength == 0.0
        assert k1_f3.band("kick").onset is False

        # Drop to floor for 1 frame (60 ms since kick 1) then fire Kick 2 at 60 ms -> blocked by 80 ms cooldown
        analyzer.analyze(floor, timestamp=t)
        t += dt  # now +80 ms? Wait: k1_f1 was at t0; +20(f2), +40(f3), +60(floor) -> test at +60ms directly
        # Re-run tight cooldown scenario explicitly from a fresh hit
        analyzer.analyze(floor, timestamp=t)
        t += 0.12  # well past cooldown

        hit_a = analyzer.analyze(kick, timestamp=t)
        assert hit_a.band("kick").onset is True

        # Return to floor at +20 ms, then hit again at +40 ms (< 80 ms cooldown) -> MUST suppress
        analyzer.analyze(floor, timestamp=t + 0.02)
        hit_early = analyzer.analyze(kick, timestamp=t + 0.04)
        assert hit_early.band("kick").onset is False
        assert hit_early.band("kick").onset_strength == 0.0

        # Return to floor at +60 ms, then hit again at +100 ms (>= 80 ms cooldown) -> MUST fire
        analyzer.analyze(floor, timestamp=t + 0.06)
        hit_after = analyzer.analyze(kick, timestamp=t + 0.10)
        assert hit_after.band("kick").onset is True
        assert hit_after.band("kick").onset_strength > 0.4

    def test_high_frequency_hihat_impulse_triggers_highs_onset(self) -> None:
        analyzer = MultiBandAnalyzer(sample_rate=48000, fft_size=2048)
        quiet = [0.0] * 2048
        hihat = _sine_wave(12000.0, 2048, amplitude=0.45)

        for i in range(10):
            analyzer.analyze(quiet, timestamp=i * 0.02)

        hit = analyzer.analyze(hihat, timestamp=0.20)
        assert hit.band("highs").onset is True
        assert hit.band("highs").onset_strength > 0.4
        assert hit.band("sub_bass").onset is False
        assert hit.band("kick").onset is False

    def test_baseline_adapts_and_slow_swell_does_not_false_trigger(self) -> None:
        analyzer = MultiBandAnalyzer(sample_rate=48000, fft_size=2048)
        t = 0.0
        dt = 0.02

        # Warm up on low floor
        low_floor = _sine_wave(120.0, 2048, amplitude=0.08)
        for _ in range(30):
            analyzer.analyze(low_floor, timestamp=t)
            t += dt
        low_baseline = analyzer.analyze(low_floor, timestamp=t).band("kick").baseline
        t += dt

        # Gradual 2-second volume swell from 0.08 -> 0.48: must NOT fire false onset flashes
        swell_onsets = 0
        for step in range(1, 101):
            amp = 0.08 + (0.40 * step / 100.0)
            frame = analyzer.analyze(_sine_wave(120.0, 2048, amplitude=amp), timestamp=t)
            if frame.band("kick").onset:
                swell_onsets += 1
            t += dt
        assert swell_onsets == 0

        # Hold higher steady floor so baseline finishes adapting upward
        high_floor = _sine_wave(120.0, 2048, amplitude=0.48)
        for _ in range(30):
            frame = analyzer.analyze(high_floor, timestamp=t)
            t += dt
        adapted_baseline = frame.band("kick").baseline
        assert adapted_baseline > low_baseline * 4.0

        # Tiny bump (+5%) over adapted floor must NOT trigger
        tiny_bump = analyzer.analyze(_sine_wave(120.0, 2048, amplitude=0.50), timestamp=t)
        assert tiny_bump.band("kick").onset is False

        # Genuine strong kick over adapted floor MUST trigger
        big_kick = analyzer.analyze(_sine_wave(120.0, 2048, amplitude=0.95), timestamp=t + 0.02)
        assert big_kick.band("kick").onset is True

    def test_loud_to_silence_decays_cleanly_to_zero(self) -> None:
        analyzer = MultiBandAnalyzer(sample_rate=48000, fft_size=2048)
        loud = _sine_wave(50.0, 2048, amplitude=0.9)
        silence = [0.0] * 2048

        f_loud = analyzer.analyze(loud, timestamp=0.0)
        assert f_loud.band("sub_bass").level > 0.8

        last = f_loud
        for i in range(1, 40):
            last = analyzer.analyze(silence, timestamp=i * 0.02)
            assert last.band("sub_bass").onset is False
        assert last.is_silent is True
        assert last.band("sub_bass").level == 0.0
        assert last.band("sub_bass").raw_energy == 0.0

    def test_non_finite_clipping_and_variable_length_samples_safe(self) -> None:
        analyzer = MultiBandAnalyzer(sample_rate=48000, fft_size=2048)

        # Clipping + NaN + Inf mixed in
        corrupt = _sine_wave(1000.0, 2048, amplitude=2.5)
        corrupt[10] = float("nan")
        corrupt[20] = float("inf")
        corrupt[30] = float("-inf")

        frame = analyzer.analyze(corrupt, timestamp=1.0)
        assert 0.0 <= frame.rms <= 1.0
        assert 0.0 <= frame.peak <= 1.0
        assert math.isfinite(frame.band("mids").raw_energy)
        assert 0.0 <= frame.band("mids").level <= 1.0

        # Empty, short, and over-long windows
        assert analyzer.analyze([], timestamp=1.02).is_silent is True
        short_frame = analyzer.analyze(_sine_wave(1000.0, 512, amplitude=0.5), timestamp=1.04)
        assert short_frame.band("mids").raw_energy > 0.0
        long_frame = analyzer.analyze(_sine_wave(1000.0, 4096, amplitude=0.5), timestamp=1.06)
        assert long_frame.band("mids").raw_energy > 0.0

        # Non-monotonic timestamp jump must not permanently freeze cooldown
        back_frame = analyzer.analyze(_sine_wave(120.0, 2048, amplitude=0.9), timestamp=0.5)
        assert back_frame.timestamp == 0.5

    @pytest.mark.parametrize("extreme_val", [1e20, -1e20, 3.4e38, 1e155, 1e200])
    def test_extreme_finite_samples_never_crash_and_recover_within_1s(
        self, extreme_val: float
    ) -> None:
        analyzer = MultiBandAnalyzer(sample_rate=48000, fft_size=2048)

        # Single extreme spike at Hann peak center (index 1024) + full-window extreme burst
        spike = [0.0] * 2048
        spike[1024] = extreme_val
        f_spike = analyzer.analyze(spike, timestamp=0.0)
        assert 0.0 <= f_spike.rms <= 1.0
        assert 0.0 <= f_spike.peak <= 1.0
        for sig in f_spike.bands.values():
            assert math.isfinite(sig.raw_energy)
            assert math.isfinite(sig.flux)
            assert 0.0 <= sig.level <= 1.0

        burst = [extreme_val if (i % 2 == 0) else -extreme_val for i in range(2048)]
        f_burst = analyzer.analyze(burst, timestamp=0.02)
        for sig in f_burst.bands.values():
            assert math.isfinite(sig.raw_energy)
            assert 0.0 <= sig.level <= 1.0

        # Brief quiet gap followed by clean 120 Hz kick (amp=0.7) -> must recover smoothly < 1.0 s
        quiet = [0.0] * 2048
        t = 0.04
        for _ in range(15):  # 300 ms quiet recovery
            analyzer.analyze(quiet, timestamp=t)
            t += 0.02

        clean_kick = _sine_wave(120.0, 2048, amplitude=0.7)
        recovered_hit = analyzer.analyze(clean_kick, timestamp=t)  # t = 0.34 s (< 1.0 s)
        assert recovered_hit.band("kick").onset is True
        assert recovered_hit.band("kick").onset_strength > 0.3
        assert recovered_hit.band("kick").level > 0.5

        # Sustaining clean audio up to < 1.0 s reaches bright steady level
        last = recovered_hit
        for _ in range(20):  # up to t = 0.74 s (< 1.0 s)
            t += 0.02
            last = analyzer.analyze(clean_kick, timestamp=t)
        assert last.band("kick").level > 0.65

    def test_extreme_band_gain_does_not_overflow_to_non_finite(self) -> None:
        huge_band = BandConfig(id="huge", name="Huge", low_hz=75.0, high_hz=180.0, gain=1e308)
        analyzer = MultiBandAnalyzer(bands=(huge_band,), sample_rate=48000, fft_size=2048)
        frame = analyzer.analyze(_sine_wave(120.0, 2048, amplitude=0.8), timestamp=0.0)
        sig = frame.band("huge")
        assert math.isfinite(sig.raw_energy)
        assert math.isfinite(sig.flux)
        assert 0.0 <= sig.level <= 1.0

    def test_update_bands_dynamic_reconfiguration_and_validation(self) -> None:
        analyzer = MultiBandAnalyzer(sample_rate=48000, fft_size=2048)
        kick_tone = _sine_wave(120.0, 2048, amplitude=0.5)
        for i in range(15):
            analyzer.analyze(kick_tone, timestamp=i * 0.02)

        before_baseline = analyzer.analyze(kick_tone, timestamp=0.30).band("kick").baseline
        assert before_baseline > 0.1

        # Update bands: keep kick frequency identical (preserves baseline), retune highs, add air
        new_bands = (
            BandConfig(id="kick", name="Kick", low_hz=75.0, high_hz=180.0, onset_threshold=1.5),
            BandConfig(id="air", name="Air", low_hz=12000.0, high_hz=20000.0),
        )
        analyzer.update_bands(new_bands)
        assert analyzer.band_ids == ("kick", "air")

        next_frame = analyzer.analyze(_sine_wave(15000.0, 2048, amplitude=0.6), timestamp=0.32)
        assert set(next_frame.bands.keys()) == {"kick", "air"}
        # Preserved kick baseline from prior state
        assert next_frame.band("kick").baseline >= before_baseline * 0.9
        # Newly added air band immediately detects 15 kHz tone
        assert next_frame.band("air").raw_energy > 0.35
        assert next_frame.band("air").level > 0.8

        # Invalid updates must raise and leave active bands untouched
        with pytest.raises(ValueError):
            analyzer.update_bands(
                (
                    BandConfig(id="dup", name="A", low_hz=20.0, high_hz=80.0),
                    BandConfig(id="dup", name="B", low_hz=80.0, high_hz=200.0),
                )
            )
        with pytest.raises(TypeError):
            analyzer.update_bands(["not-a-band"])  # type: ignore[list-item]
        with pytest.raises(TypeError):
            analyzer.update_bands("kick")  # type: ignore[arg-type]
        assert analyzer.band_ids == ("kick", "air")

    def test_analyzer_config_and_constructor_validation(self) -> None:
        cfg = AnalyzerConfig(sample_rate=48000, fft_size=1024, noise_floor=1e-5)
        analyzer = MultiBandAnalyzer(config=cfg)
        assert analyzer.fft_size == 1024
        with pytest.raises(ValueError):
            MultiBandAnalyzer(config=cfg, sample_rate=48000)
        with pytest.raises(ValueError):
            AnalyzerConfig(fft_size=1000)
