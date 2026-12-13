# KSL-02 Stage 2 — Build & Verification Receipt

- **KSL ID:** `KSL-02` — PipeWire 48 kHz Monitor Audio & Multi-Band Onset Engine
- **Date:** 2026-12-13
- **Role:** Field Agent Builder (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6
- **Governing Maps:** `receipts/ksl02_stage1_map.md`, `receipts/ksl02_stage1_remap1.md`
- **Governing Contracts Read:** `UKSLMap.md`, `contracts/builder_invariants.md`, `Standards.md`, `src/openrgb_ring_synth/models.py`

---

## 1. Daily Contract Acceptance (2026-12-13)

I explicitly accept **`contracts/builder_invariants.md`** in full for **2026-12-13**, together with the Ultra Kernel in `UKSLMap.md`, `Standards.md`, and Terminus Protocol U-KSL Core Canon v0.6. All code, tests, and receipts were built strictly inside the approved Stage 1 map + local remap (`ksl02_stage1_remap1.md`) and within the authorized KSL-02 file boundary, using zero external runtime dependencies inside `.venv`.

---

## 2. File Inventory (Strictly Inside KSL-02 Boundary)

### Created Files
- `src/openrgb_ring_synth/audio/__init__.py` — Public package exports (`__all__`) for DSP and PipeWire monitor capture APIs.
- `src/openrgb_ring_synth/audio/dsp.py` — Pure-Python radix-2 half-size complex-packing `RealFFT` (periodic Hann & rectangular windows), `SampleRingBuffer`, `AnalyzerConfig`, and thread-safe `MultiBandAnalyzer`.
- `src/openrgb_ring_synth/audio/capture.py` — Monitor-only invariant gate (`validate_monitor_device`, `build_parec_command`), `float32le` stereo-to-mono decoder (`decode_pcm_float32_to_mono`), `PcmStream` protocol, `SubprocessPcmStream`, `CaptureConfig`, `CaptureState`, `CaptureStats`, and `PipeWireMonitorCapture`.
- `tests/test_audio_dsp.py` — 27 deterministic offline tests covering `RealFFT` exactness vs. direct DFT, `< 5 ms` 2048-point benchmark, `SampleRingBuffer`, pure sine band isolation (50 Hz, 120 Hz, 1000 Hz, 10,000 Hz, 14,000 Hz), quiet hi-hat detection under loud sub-bass, Parseval parity, pure silence, 1-frame kick & hi-hat onsets, cooldown gating, baseline adaptation, slow-swell rejection, NaN/Inf/clipping safety, and dynamic `update_bands`.
- `tests/test_audio_capture.py` — 24 deterministic offline tests covering monitor-only safety enforcement (rejecting empty devices, `@DEFAULT_SOURCE@`, `@DEFAULT_SINK@`, mic names, and flag injection), `parec` command flags, `float32le` decoding & unaligned byte chunks, threaded lifecycle & context manager, EOF/spawn error exponential backoff & recovery, idle silence emission, callback fault isolation, and real `SubprocessPcmStream` teardown (zero zombies + SIGKILL escalation).
- `receipts/ksl02_stage1_map.md` — KSL-02 Stage 1 local map.
- `receipts/ksl02_stage1_remap1.md` — KSL-02 Stage 1 local remap receipt for band-local Hann boundary sidelobe rejection.
- `receipts/ksl02_stage2_build.md` — This Stage 2 build receipt.

### Modified Files Outside KSL-02 Boundary
- **None.** (`pyproject.toml`, `models.py`, `topology/`, `sdk/`, `compositor/`, `presets/`, and all governance files remain completely untouched.)

---

## 3. Architecture & Design Notes

1. **Zero External Runtime Dependencies (`audio/dsp.py`):**
   - Pure Python 3.14 stdlib only. `RealFFT` packs `N=2048` real samples into `M=1024` complex values (`z[m] = x[2m] + j*x[2m+1]`) with pre-permuted periodic Hann window weights, unrolled stages 1–2, precomputed stage twiddles, and folded unpack twiddles `(-0.5j * W_N^k)`.
   - Matches naive direct DFT within `< 1e-9` (observed `~1e-12` on 2048-point multi-tone signals) while executing in **`1.412 ms` median** (`1.664 ms` median for full `MultiBandAnalyzer.analyze()`).
2. **Parseval-Calibrated Multi-Band Energy, AGC & Crisp 1-Frame Onsets (`audio/dsp.py`):**
   - Uses Parseval normalization (`1 / (N * sum(w[n]^2))`) so tonal energy is calibrated identically across narrow low-frequency bands (`sub_bass`: 20–75 Hz) and wide high-frequency bands (`highs`: 5000–16000 Hz), ensuring crisp 10 kHz and 14 kHz hi-hat detection.
   - Combines half-wave-rectified positive per-bin spectral `flux`, pre-update rolling exponential `baseline`, `band.onset_threshold`, and `band.cooldown_ms` so kicks and hats fire sharp 1-frame triggers without false firing on steady tones, silence, or slow volume swells.
   - Sanitizes `NaN`/`±Inf` samples via IEEE-754 finite-sum check (zero overhead on clean frames) and clamps `AudioFrame.rms`/`peak` into `[0.0, 1.0]`.
3. **Local Remap Recorded (`receipts/ksl02_stage1_remap1.md`):**
   - Initial Stage 2 test run failed 2/50 tests (`50 Hz` and `120 Hz` adjacent-band isolation) because Hann's `-31.5 dB` boundary sidelobe leaked `0.0135` into `kick` (from `50 Hz`) and `0.0075` into `sub_bass` (from `120 Hz`), which independent `agc_min_reference=0.08` and `onset_min_energy=0.005` amplified into `level=0.155` and phantom cross-band onsets.
   - Returned to KSL-02 Stage 1 (`ksl02_stage1_remap1.md`), mapped band-local `±3` exterior guard-bin Hann sidelobe rejection (`sidelobe_rejection=0.035`, `sidelobe_guard_bins=3`), rebuilt cleanly, and added an explicit regression test confirming zero phantom cross-band onsets while preserving quiet `10 kHz` hi-hat detection under loud `50 Hz` sub-bass.
4. **Zero-Hijack PipeWire Monitor Capture (`audio/capture.py`):**
   - `validate_monitor_device` hard-gates every `CaptureConfig` and `build_parec_command` call to `@DEFAULT_MONITOR@` or explicit `*.monitor` output sink monitors.
   - `PipeWireMonitorCapture` uses a `select`-polled `SubprocessPcmStream` (`parec --raw --format=float32le --rate=48000 --channels=2 --device=@DEFAULT_MONITOR@ --latency-msec=15 --client-name=openrgb-ring-synth --stream-name=sink-monitor`), carries partial-frame byte residuals cleanly across chunk boundaries, emits idle decayed silent frames on paused sinks, recovers automatically from EOF/spawn errors with exponential backoff (reset only after valid bytes arrive), and guarantees non-zombie `SIGTERM` → `SIGKILL` subprocess cleanup on `stop()`.

---

## 4. Fresh Verification Outputs

### 4.1 Fresh `pytest` Suite (`.venv`)
**Exact Command:**
```bash
cd /home/operator/Desktop/OpenRGBfanLED && .venv/bin/python -m pytest -v tests/test_audio_dsp.py tests/test_audio_capture.py
```

**Observed Output (Exit Code `0`, Verbatim):**
```text
============================= test session starts ==============================
platform linux -- Python 3.14.8, pytest-9.2.0, pluggy-1.7.0 -- /home/operator/Desktop/OpenRGBfanLED/.venv/bin/python
cachedir: .pytest_cache
rootdir: /home/operator/Desktop/OpenRGBfanLED
configfile: pyproject.toml
collecting ... collected 51 items

tests/test_audio_dsp.py::TestRealFFT::test_rfft_and_magnitudes_match_direct_dft[rect-8] PASSED [  1%]
tests/test_audio_dsp.py::TestRealFFT::test_rfft_and_magnitudes_match_direct_dft[rect-16] PASSED [  3%]
tests/test_audio_dsp.py::TestRealFFT::test_rfft_and_magnitudes_match_direct_dft[rect-64] PASSED [  5%]
tests/test_audio_dsp.py::TestRealFFT::test_rfft_and_magnitudes_match_direct_dft[rect-256] PASSED [  7%]
tests/test_audio_dsp.py::TestRealFFT::test_rfft_and_magnitudes_match_direct_dft[hann-8] PASSED [  9%]
tests/test_audio_dsp.py::TestRealFFT::test_rfft_and_magnitudes_match_direct_dft[hann-16] PASSED [ 11%]
tests/test_audio_dsp.py::TestRealFFT::test_rfft_and_magnitudes_match_direct_dft[hann-64] PASSED [ 13%]
tests/test_audio_dsp.py::TestRealFFT::test_rfft_and_magnitudes_match_direct_dft[hann-256] PASSED [ 15%]
tests/test_audio_dsp.py::TestRealFFT::test_validation_rejects_invalid_size_window_and_length PASSED [ 17%]
tests/test_audio_dsp.py::TestRealFFT::test_band_bin_range_partitions_and_edge_cases PASSED [ 19%]
tests/test_audio_dsp.py::TestRealFFT::test_2048_point_fft_execution_under_5ms PASSED [ 21%]
tests/test_audio_dsp.py::TestSampleRingBuffer::test_ring_buffer_windowing_and_clear PASSED [ 23%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_pure_sine_tones_isolate_expected_band[50.0-sub_bass] PASSED [ 25%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_pure_sine_tones_isolate_expected_band[120.0-kick] PASSED [ 27%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_pure_sine_tones_isolate_expected_band[1000.0-mids] PASSED [ 29%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_pure_sine_tones_isolate_expected_band[10000.0-highs] PASSED [ 31%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_pure_sine_tones_isolate_expected_band[14000.0-highs] PASSED [ 33%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_quiet_hihat_remains_detectable_during_loud_sub_bass PASSED [ 35%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_parseval_tonal_parity_between_sub_bass_and_highs PASSED [ 37%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_pure_silence_yields_zero_levels_and_no_false_onsets PASSED [ 39%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_kick_impulse_fires_crisp_one_frame_onset_and_respects_cooldown PASSED [ 41%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_high_frequency_hihat_impulse_triggers_highs_onset PASSED [ 43%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_baseline_adapts_and_slow_swell_does_not_false_trigger PASSED [ 45%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_loud_to_silence_decays_cleanly_to_zero PASSED [ 47%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_non_finite_clipping_and_variable_length_samples_safe PASSED [ 49%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_update_bands_dynamic_reconfiguration_and_validation PASSED [ 50%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_analyzer_config_and_constructor_validation PASSED [ 52%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_accepts_default_and_explicit_sink_monitors[@DEFAULT_MONITOR@] PASSED [ 54%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_accepts_default_and_explicit_sink_monitors[alsa_output.pci-0000_0c_00.6.iec958-stereo.monitor] PASSED [ 56%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_accepts_default_and_explicit_sink_monitors[bluez_output.AA_BB_CC_DD_EE_FF.a2dp-sink.monitor] PASSED [ 58%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[] PASSED [ 60%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[   ] PASSED [ 62%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[@DEFAULT_SOURCE@] PASSED [ 64%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[@DEFAULT_SINK@] PASSED [ 66%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[alsa_input.pci-0000_0c_00.6.analog-stereo] PASSED [ 68%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[bluez_input.AA_BB_CC_DD_EE_FF.headset] PASSED [ 70%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[.monitor] PASSED [ 72%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[@DEFAULT_SOURCE@.monitor] PASSED [ 74%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[--device=@DEFAULT_SOURCE@] PASSED [ 76%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[alsa_output.foo.monitor --device=@DEFAULT_SOURCE@] PASSED [ 78%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[alsa_output.foo.monitor\n] PASSED [ 80%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_non_string_device PASSED [ 82%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_build_parec_command_strictly_targets_monitor_48k_float32 PASSED [ 84%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_capture_config_rejects_invalid_parameters PASSED [ 86%]
tests/test_audio_capture.py::TestPcmDecodingAndSynchronousPipeline::test_decode_stereo_and_mono_float32_and_sanitize_non_finite PASSED [ 88%]
tests/test_audio_capture.py::TestPcmDecodingAndSynchronousPipeline::test_feed_pcm_bytes_handles_arbitrary_byte_chunk_boundaries PASSED [ 90%]
tests/test_audio_capture.py::TestThreadedCaptureLifecycleAndRecovery::test_mock_stream_lifecycle_context_manager_and_update_bands PASSED [ 92%]
tests/test_audio_capture.py::TestThreadedCaptureLifecycleAndRecovery::test_eof_and_spawn_error_trigger_backoff_and_clean_recovery PASSED [ 94%]
tests/test_audio_capture.py::TestThreadedCaptureLifecycleAndRecovery::test_idle_stream_emits_silent_frames_and_faulty_callback_isolated PASSED [ 96%]
tests/test_audio_capture.py::TestThreadedCaptureLifecycleAndRecovery::test_subprocess_pcm_stream_reads_and_reaps_without_zombies PASSED [ 98%]
tests/test_audio_capture.py::TestThreadedCaptureLifecycleAndRecovery::test_subprocess_stream_escalates_to_sigkill_if_sigterm_ignored PASSED [100%]

============================== 51 passed in 0.92s ==============================
```

### 4.2 2048-Sample Pure-Python DSP Performance Benchmark
**Observed Output (100 runs after 10-run warmup in `.venv`, Python 3.14.8):**
```text
BENCHMARK RealFFT(2048).magnitudes: median=1.412ms mean=1.419ms p95=1.439ms
BENCHMARK MultiBandAnalyzer(2048).analyze: median=1.664ms mean=1.672ms p95=1.722ms
```
Both pure FFT (`1.412 ms`) and full multi-band DSP analysis (`1.664 ms`) run well under the `< 5 ms` per-frame budget.

### 4.3 Live PipeWire Sink Monitor Smoke Check (~1.5 s)
**Exact Invocation Summary:**
Started `PipeWireMonitorCapture()` with default `CaptureConfig` (`@DEFAULT_MONITOR@`, `48000 Hz`, `2ch`, `float32le`, `latency_ms=15`) against live `PulseAudio (on PipeWire 1.6.10)`, inspected `pactl list source-outputs`, `pactl list sources short`, and `pactl list cards` while active, let it stream for `~1.5 s`, stopped via `cap.stop()`, and checked `pgrep -x parec || pgrep -x pacat || echo "NO_PAREC_OR_PACAT_RUNNING"`.

**Observed Output (Verbatim Key Excerpts):**
```text
Cards before: ['Name: alsa_card.pci-0000_01_00.1', 'Active Profile: off', 'Name: alsa_card.pci-0000_0c_00.1', 'Active Profile: off', 'Name: alsa_card.pci-0000_0c_00.6', 'Active Profile: output:iec958-stereo+input:analog-stereo']
Capture command: ('parec', '--raw', '--format=float32le', '--rate=48000', '--channels=2', '--device=@DEFAULT_MONITOR@', '--latency-msec=15', '--client-name=openrgb-ring-synth', '--stream-name=sink-monitor')
Sources short:
61	alsa_output.pci-0000_0c_00.6.iec958-stereo.monitor	PipeWire	s32le 2ch 48000Hz	IDLE
62	alsa_input.pci-0000_0c_00.6.analog-stereo	PipeWire	s32le 2ch 48000Hz	SUSPENDED
Active source-outputs matching openrgb-ring-synth:
  Source Output #112
  Source: 61
  Sample Specification: float32le 2ch 48000Hz
  application.name = "openrgb-ring-synth"
  media.name = "sink-monitor"
  node.latency = "720/48000"
  target.object = "alsa_output.pci-0000_0c_00.6.iec958-stereo"
  stream.capture.sink = "true"
Cards unchanged during capture: True
Live stats: CaptureStats(state=<CaptureState.RUNNING: 'running'>, device='@DEFAULT_MONITOR@', frames_processed=125, reconnect_count=0, last_error=None, is_running=True)
Latest live AudioFrame: {'timestamp': 36999.774892609, 'sample_rate': 48000, 'rms': 0.0, 'peak': 0.0, 'bands': {'sub_bass': {'band_id': 'sub_bass', 'level': 0.0, 'raw_energy': 0.0, 'baseline': 0.0, 'flux': 0.0, 'onset': False, 'onset_strength': 0.0}, 'kick': {'band_id': 'kick', 'level': 0.0, 'raw_energy': 0.0, 'baseline': 0.0, 'flux': 0.0, 'onset': False, 'onset_strength': 0.0}, 'mids': {'band_id': 'mids', 'level': 0.0, 'raw_energy': 0.0, 'baseline': 0.0, 'flux': 0.0, 'onset': False, 'onset_strength': 0.0}, 'highs': {'band_id': 'highs', 'level': 0.0, 'raw_energy': 0.0, 'baseline': 0.0, 'flux': 0.0, 'onset': False, 'onset_strength': 0.0}}, 'is_silent': True, 'source_connected': True, 'sequence': 124}
After stop stats: CaptureStats(state=<CaptureState.STOPPED: 'stopped'>, device='@DEFAULT_MONITOR@', frames_processed=125, reconnect_count=0, last_error=None, is_running=False)
NO_PAREC_OR_PACAT_RUNNING
```

---

## 5. Honest Caveats & Unverified Boundaries

- **Bluetooth Headset A2DP Retention (Unverified Live on Hardware Right Now):** No `bluez_card.*` Bluetooth headset was connected on the host during this smoke check (`pactl list cards` listed only the three PCI ALSA cards). However, `pactl list source-outputs` proved live that `parec --device=@DEFAULT_MONITOR@` sets `stream.capture.sink = "true"` and binds strictly to output monitor source `61` (`alsa_output.pci-0000_0c_00.6.iec958-stereo.monitor`) while microphone source `62` (`alsa_input.pci-0000_0c_00.6.analog-stereo`) remained `SUSPENDED` and all card profiles remained unchanged. Live Bluetooth A2DP profile check should be re-verified when the `soundcore Q20i` headset is paired/connected.
- **No Active Audio Playback During Smoke Check:** Host output sink was silent during the 1.5 s live smoke check (`is_silent=True`, `rms=0.0`, `frames_processed=125`); active full-spectrum tone and onset verification was executed deterministically in `tests/test_audio_dsp.py` and `tests/test_audio_capture.py`.
- **Git Operations:** No `git commit` or `git push` was executed, per Orchestrator instructions.
