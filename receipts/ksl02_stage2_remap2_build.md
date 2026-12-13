# KSL-02 Stage 2 — Local Remap 2 Build & Verification Receipt

- **KSL ID:** `KSL-02` — PipeWire 48 kHz Monitor Audio & Multi-Band Onset Engine
- **Date:** 2026-12-13
- **Role:** Field Agent Builder (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6
- **Governing Map:** `receipts/ksl02_stage1_remap2.md` *(following `ksl02_stage1_map.md`, `ksl02_stage1_remap1.md`, and `ksl02_stage3_audit.md`)*
- **Governing Contracts Read:** `UKSLMap.md`, `contracts/builder_invariants.md`, `Standards.md`, `src/openrgb_ring_synth/models.py`

---

## 1. Daily Contract Acceptance (2026-12-13)

I explicitly accept **`contracts/builder_invariants.md`** in full for **2026-12-13**, together with the Ultra Kernel in `UKSLMap.md`, `Standards.md`, and Terminus Protocol U-KSL Core Canon v0.6. All changes were executed strictly within `receipts/ksl02_stage1_remap2.md` and the authorized KSL-02 file boundary, preserving all prior valid work and receipts untouched (`ksl02_stage1_map.md`, `ksl02_stage1_remap1.md`, `ksl02_stage2_build.md`, `ksl02_stage3_audit.md`).

---

## 2. Modified & Created Files (Strictly Inside KSL-02 Boundary)

### Modified Files
- `src/openrgb_ring_synth/audio/dsp.py`
  - Added `DEFAULT_MAX_SAMPLE_AMPLITUDE = 16.0` (`+24 dBFS` float headroom) and `DEFAULT_AGC_MAX_REFERENCE = 1.0` (`0 dBFS` full-scale RMS reference cap) plus validated `AnalyzerConfig.max_sample_amplitude` (`(0, 1e6]`) and `AnalyzerConfig.agc_max_reference` (`>= agc_min_reference`).
  - Hardened `MultiBandAnalyzer._prepare_window()` so non-finite values sanitize to `0.0` and finite values exceeding `max_sample_amplitude` clamp into `[-max_sample_amplitude, +max_sample_amplitude]` (preserving zero extra per-sample overhead on normal frames while preventing `sq_sum` / `mag * mag` float64 overflow on `1e155` / `1e200`).
  - Added defensive `math.isfinite(...)` guards on `rms`, `raw_energy`, `flux`, and `neighbor_energy` (protecting against extreme `band.gain` overflow).
  - Bounded `state.agc_peak` to `[agc_min_reference, agc_max_reference]` and capped baseline update input at `agc_max_reference` so transient `1e20` / `3.4e38` PCM glitches cannot wedge AGC or baseline into multi-minute blackouts.
- `src/openrgb_ring_synth/audio/capture.py`
  - Added `CaptureConfig.max_sample_amplitude` (propagated to `decode_pcm_float32_to_mono` and default `MultiBandAnalyzer`).
  - Updated `decode_pcm_float32_to_mono(..., max_amplitude=16.0)` to sanitize non-finite float32 values to `0.0` and clamp finite samples to `[-max_amplitude, +max_amplitude]` prior to stereo averaging.
  - Hardened `_validate_cli_token` and `validate_monitor_device` to reject any non-printable or whitespace character (`ch.isspace() or not ch.isprintable()`, blocking `\x7f` DEL and C1 control chars).
  - Hardened `validate_monitor_device` to reject input-prefixed source names (`alsa_input.`, `bluez_input.`, `input.`, case-insensitive) even with a `.monitor` suffix.
  - Added `_validate_executable` shared by `build_parec_command` and `CaptureConfig` (non-empty trimmed string, no leading `-`, printable non-whitespace chars only).
  - Cleared `_residual`, `_ring`, `_pending_samples`, and analyzer rolling state at the start of `PipeWireMonitorCapture.start()` so repeated `stop() -> start()` cycles restart cleanly without stale pipeline carryover.
- `src/openrgb_ring_synth/audio/__init__.py`
  - Exported `DEFAULT_AGC_MAX_REFERENCE` and `DEFAULT_MAX_SAMPLE_AMPLITUDE`.
- `tests/test_audio_dsp.py`
  - Added 6 deterministic regression tests (`1e20`, `-1e20`, `3.4e38`, `1e155`, `1e200` Hann-center spike + full burst + `< 1.0 s` clean `120 Hz` recovery, and `band.gain=1e308` overflow resilience).
- `tests/test_audio_capture.py`
  - Added 19 deterministic regression tests covering `\x7f`/C1 control chars, input-prefixed `.monitor` rejections, invalid `executable` rejections, `decode_pcm_float32_to_mono` extreme clamping, `feed_pcm_bytes` `< 1.0 s` recovery after a `3.4e38` glitch hop, and clean `stop() -> start()` restart hygiene.

### Created Receipts
- `receipts/ksl02_stage1_remap2.md`
- `receipts/ksl02_stage2_remap2_build.md` *(this file)*

### Preserved Untouched
- `pyproject.toml`, `models.py`, `topology/`, `sdk/`, `compositor/`, `presets/`, all governance files, and all prior receipts (`ksl02_stage1_map.md`, `ksl02_stage1_remap1.md`, `ksl02_stage2_build.md`, `ksl02_stage3_audit.md`). `git diff --stat` is empty.

---

## 3. Fresh Verification Outputs

### 3.1 Fresh `pytest` Suite (`.venv`)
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
collecting ... collected 76 items

tests/test_audio_dsp.py::TestRealFFT::test_rfft_and_magnitudes_match_direct_dft[rect-8] PASSED [  1%]
tests/test_audio_dsp.py::TestRealFFT::test_rfft_and_magnitudes_match_direct_dft[rect-16] PASSED [  2%]
tests/test_audio_dsp.py::TestRealFFT::test_rfft_and_magnitudes_match_direct_dft[rect-64] PASSED [  3%]
tests/test_audio_dsp.py::TestRealFFT::test_rfft_and_magnitudes_match_direct_dft[rect-256] PASSED [  5%]
tests/test_audio_dsp.py::TestRealFFT::test_rfft_and_magnitudes_match_direct_dft[hann-8] PASSED [  6%]
tests/test_audio_dsp.py::TestRealFFT::test_rfft_and_magnitudes_match_direct_dft[hann-16] PASSED [  7%]
tests/test_audio_dsp.py::TestRealFFT::test_rfft_and_magnitudes_match_direct_dft[hann-64] PASSED [  9%]
tests/test_audio_dsp.py::TestRealFFT::test_rfft_and_magnitudes_match_direct_dft[hann-256] PASSED [ 10%]
tests/test_audio_dsp.py::TestRealFFT::test_validation_rejects_invalid_size_window_and_length PASSED [ 11%]
tests/test_audio_dsp.py::TestRealFFT::test_band_bin_range_partitions_and_edge_cases PASSED [ 13%]
tests/test_audio_dsp.py::TestRealFFT::test_2048_point_fft_execution_under_5ms PASSED [ 14%]
tests/test_audio_dsp.py::TestSampleRingBuffer::test_ring_buffer_windowing_and_clear PASSED [ 15%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_pure_sine_tones_isolate_expected_band[50.0-sub_bass] PASSED [ 17%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_pure_sine_tones_isolate_expected_band[120.0-kick] PASSED [ 18%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_pure_sine_tones_isolate_expected_band[1000.0-mids] PASSED [ 19%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_pure_sine_tones_isolate_expected_band[10000.0-highs] PASSED [ 21%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_pure_sine_tones_isolate_expected_band[14000.0-highs] PASSED [ 22%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_quiet_hihat_remains_detectable_during_loud_sub_bass PASSED [ 23%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_parseval_tonal_parity_between_sub_bass_and_highs PASSED [ 25%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_pure_silence_yields_zero_levels_and_no_false_onsets PASSED [ 26%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_kick_impulse_fires_crisp_one_frame_onset_and_respects_cooldown PASSED [ 27%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_high_frequency_hihat_impulse_triggers_highs_onset PASSED [ 28%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_baseline_adapts_and_slow_swell_does_not_false_trigger PASSED [ 30%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_loud_to_silence_decays_cleanly_to_zero PASSED [ 31%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_non_finite_clipping_and_variable_length_samples_safe PASSED [ 32%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_extreme_finite_samples_never_crash_and_recover_within_1s[1e+20] PASSED [ 34%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_extreme_finite_samples_never_crash_and_recover_within_1s[-1e+20] PASSED [ 35%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_extreme_finite_samples_never_crash_and_recover_within_1s[3.4e+38] PASSED [ 36%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_extreme_finite_samples_never_crash_and_recover_within_1s[1e+155] PASSED [ 38%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_extreme_finite_samples_never_crash_and_recover_within_1s[1e+200] PASSED [ 39%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_extreme_band_gain_does_not_overflow_to_non_finite PASSED [ 40%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_update_bands_dynamic_reconfiguration_and_validation PASSED [ 42%]
tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_analyzer_config_and_constructor_validation PASSED [ 43%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_accepts_default_and_explicit_sink_monitors[@DEFAULT_MONITOR@] PASSED [ 44%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_accepts_default_and_explicit_sink_monitors[alsa_output.pci-0000_0c_00.6.iec958-stereo.monitor] PASSED [ 46%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_accepts_default_and_explicit_sink_monitors[bluez_output.AA_BB_CC_DD_EE_FF.a2dp-sink.monitor] PASSED [ 47%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[] PASSED [ 48%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[   ] PASSED [ 50%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[@DEFAULT_SOURCE@] PASSED [ 51%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[@DEFAULT_SINK@] PASSED [ 52%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[alsa_input.pci-0000_0c_00.6.analog-stereo] PASSED [ 53%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[bluez_input.AA_BB_CC_DD_EE_FF.headset] PASSED [ 55%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[alsa_input.pci-0000_0c_00.6.analog-stereo.monitor] PASSED [ 56%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[bluez_input.88_0E_85_58_59_F6.headset.monitor] PASSED [ 57%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[input.mic.monitor] PASSED [ 59%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[ALSA_INPUT.mic.monitor] PASSED [ 60%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[.monitor] PASSED [ 61%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[@DEFAULT_SOURCE@.monitor] PASSED [ 63%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[--device=@DEFAULT_SOURCE@] PASSED [ 64%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[alsa_output.foo.monitor --device=@DEFAULT_SOURCE@] PASSED [ 65%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[alsa_output.foo.monitor\n] PASSED [ 67%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[alsa_output.foo\x7f.monitor] PASSED [ 68%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_microphones_empty_and_injected_devices[alsa_output.foo\x85.monitor] PASSED [ 69%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_non_string_device PASSED [ 71%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_build_parec_command_strictly_targets_monitor_48k_float32 PASSED [ 72%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_capture_config_rejects_invalid_parameters PASSED [ 73%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_invalid_executable_tokens[] PASSED [ 75%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_invalid_executable_tokens[   ] PASSED [ 76%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_invalid_executable_tokens[ parec] PASSED [ 77%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_invalid_executable_tokens[parec ] PASSED [ 78%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_invalid_executable_tokens[-parec] PASSED [ 80%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_invalid_executable_tokens[--evil] PASSED [ 81%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_invalid_executable_tokens[parec\nfoo] PASSED [ 82%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_invalid_executable_tokens[parec\x00foo] PASSED [ 84%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_invalid_executable_tokens[parec\x7f] PASSED [ 85%]
tests/test_audio_capture.py::TestMonitorOnlySafetyInvariant::test_rejects_invalid_executable_tokens[parec --device=@DEFAULT_SOURCE@] PASSED [ 86%]
tests/test_audio_capture.py::TestPcmDecodingAndSynchronousPipeline::test_decode_stereo_and_mono_float32_and_sanitize_non_finite PASSED [ 88%]
tests/test_audio_capture.py::TestPcmDecodingAndSynchronousPipeline::test_decode_clamps_extreme_float32_amplitudes PASSED [ 89%]
tests/test_audio_capture.py::TestPcmDecodingAndSynchronousPipeline::test_feed_pcm_bytes_recovers_within_1s_after_3_4e38_glitch_hop PASSED [ 90%]
tests/test_audio_capture.py::TestPcmDecodingAndSynchronousPipeline::test_feed_pcm_bytes_handles_arbitrary_byte_chunk_boundaries PASSED [ 92%]
tests/test_audio_capture.py::TestThreadedCaptureLifecycleAndRecovery::test_mock_stream_lifecycle_context_manager_and_update_bands PASSED [ 93%]
tests/test_audio_capture.py::TestThreadedCaptureLifecycleAndRecovery::test_restart_clears_prior_ring_and_residual_state PASSED [ 94%]
tests/test_audio_capture.py::TestThreadedCaptureLifecycleAndRecovery::test_eof_and_spawn_error_trigger_backoff_and_clean_recovery PASSED [ 96%]
tests/test_audio_capture.py::TestThreadedCaptureLifecycleAndRecovery::test_idle_stream_emits_silent_frames_and_faulty_callback_isolated PASSED [ 97%]
tests/test_audio_capture.py::TestThreadedCaptureLifecycleAndRecovery::test_subprocess_pcm_stream_reads_and_reaps_without_zombies PASSED [ 98%]
tests/test_audio_capture.py::TestThreadedCaptureLifecycleAndRecovery::test_subprocess_stream_escalates_to_sigkill_if_sigterm_ignored PASSED [100%]

============================== 76 passed in 1.29s ==============================
```

### 3.2 Post-Remap DSP Timing & Exact Auditor S1A/S1B Challenge Re-Checks
```text
BENCH RealFFT(2048).magnitudes: median=1.429ms p95=1.502ms
BENCH MultiBandAnalyzer(2048).analyze: median=1.677ms p95=1.839ms
S1A_NO_GAP val=1.0e+20 t=0.10s kick.raw=0.4949 kick.level=0.5262 kick.baseline=0.2002
S1A_NO_GAP val=1.0e+20 t=0.50s kick.raw=0.4949 kick.level=0.5897 kick.baseline=0.4009
S1A_NO_GAP val=1.0e+20 t=0.90s kick.raw=0.4949 kick.level=0.6920 kick.baseline=0.4649
S1A_NO_GAP val=3.4e+38 t=0.10s kick.raw=0.4949 kick.level=0.5262 kick.baseline=0.2002
S1A_NO_GAP val=3.4e+38 t=0.50s kick.raw=0.4949 kick.level=0.5897 kick.baseline=0.4009
S1A_NO_GAP val=3.4e+38 t=0.90s kick.raw=0.4949 kick.level=0.6920 kick.baseline=0.4649
S1B val=1.0e+155 rms=0.3536 kick.raw=0.0361 kick.level=0.4063
S1B val=1.0e+200 rms=0.3536 kick.raw=0.0361 kick.level=0.4063
```

---

## 4. Honest Status & Next Step

- Both Signals **S1 (S1A & S1B)** and **S2** from `receipts/ksl02_stage3_audit.md` are resolved cleanly within `UKSLMap.md` and covered by fresh passing tests (`76 passed in 1.29s`).
- Live PipeWire smoke check & Bluetooth caveats remain as documented in `receipts/ksl02_stage2_build.md` (no Bluetooth headset currently connected on host; live PipeWire monitor binding & zero-leak teardown verified previously and unchanged in command/subprocess mechanics).
- No `git commit` or `git push` executed. Ready for **KSL-02 Stage 3 Re-Audit**.
