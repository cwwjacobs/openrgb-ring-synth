# KSL-02 Stage 3 — Audit & Verification Receipt

- **KSL ID:** `KSL-02` — PipeWire 48 kHz Monitor Audio & Multi-Band Onset Engine
- **Date:** 2026-12-13
- **Role:** Field Agent Auditor (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6
- **Audited Receipts:** `receipts/ksl02_stage1_map.md`, `receipts/ksl02_stage1_remap1.md`, `receipts/ksl02_stage2_build.md`
- **Governing Documents Read:** `UKSLMap.md`, `contracts/auditor_invariants.md`, `contracts/builder_invariants.md`, `Standards.md`, `src/openrgb_ring_synth/models.py`, `pyproject.toml`
- **Verdict:** **FAIL** (Route to **KSL-02 Stage 1 — Local Remap 2**)

---

## 1. Daily Contract Acceptance (2026-12-13)

I explicitly accept **`contracts/auditor_invariants.md`** in full for **2026-12-13**, together with the Ultra Kernel in `UKSLMap.md`, `contracts/builder_invariants.md`, `Standards.md`, and Terminus Protocol U-KSL Core Canon v0.6. I verified Stage 2 adherence to the Stage 1 maps first, executed fresh verification and adversarial challenge commands inside `.venv`, made **zero edits** to production source code, configs, or tests (writing only this audit receipt), and report all findings and unverified boundaries honestly.

---

## 2. Stage 2 Adherence Check (First Gate)

| Check Area | Governing Source | Result | Evidence |
| --- | --- | --- | --- |
| Authorized KSL-02 File Boundary & Exclusions | `receipts/ksl02_stage1_map.md` §2–§3, `builder_invariants.md` §2 | **PASS** | `git diff --stat` is empty (all tracked governance files & `pyproject.toml` untouched). `stat` timestamps confirm `models.py`, `__init__.py`, `sdk/*.py`, `topology/*.py`, and `receipts/ksl01_*.md` were untouched since `<= 14:27:46` (prior to KSL-02 start at `14:31:55`). Only authorized KSL-02 files were created (`src/openrgb_ring_synth/audio/{__init__,dsp,capture}.py`, `tests/test_audio_{dsp,capture}.py`, `receipts/ksl02_*.md`). Parallel KSL-03 files in `compositor/` and `presets/` ignored as instructed. |
| Local Remap 1 Ultra Contract Compliance & Stage Discipline | `receipts/ksl02_stage1_remap1.md`, `UKSLMap.md` §8, `builder_invariants.md` §2 | **PASS** | `ksl02_stage1_remap1.md` (`14:36:50`) was written *before* editing `dsp.py` (`14:37:19`) and `test_audio_dsp.py` (`14:37:27`). Stays strictly inside the Ultra Map contract (zero contract/API weakening; existing isolation assertions kept intact and strengthened with zero-phantom-onset + quiet-hi-hat-under-loud-sub-bass regression tests). |
| Zero External Runtime Dependencies | `pyproject.toml`, `Standards.md` §1, `ksl02_stage1_map.md` §2 | **PASS** | `pyproject.toml` untouched (`dependencies = []`). AST import audit of all 3 `src/openrgb_ring_synth/audio/*.py` modules confirms strictly Python 3.14 stdlib + internal `openrgb_ring_synth` imports (`external=[]`). |
| Isolated Importability & Modular Architecture | `UKSLMap.md` Kernel #1 & §6, `Standards.md` §1 | **PASS** | All 3 audio modules import cleanly in isolated subprocesses with exit code 0, empty stdout/stderr, and `threading.active_count() == 1`. Clean decoupling between `RealFFT`/`MultiBandAnalyzer`, `PcmStream`/`SubprocessPcmStream`, and `PipeWireMonitorCapture`. |
| Monitor-Only Capture Invariant (Zero Audio Hijacking) | `UKSLMap.md` Kernel #2, `builder_invariants.md` §3, `ksl02_stage1_map.md` §2 | **PASS** *(minor hardening in S2)* | Rejects all 9 required bypass/injection probes (`@DEFAULT_SOURCE@`, `bluez_input.88:0E:85:58:59:F6`, `alsa_input.pci`, `--device=mic`, `" foo.monitor"`, `""`, `None`, `"monitor"`, `"foo.monitor\n--bad"`). Live PipeWire check confirms `stream.capture.sink = "true"`, bound to output `.monitor` source 61, mic source 62 left `SUSPENDED`, zero leaked `parec` processes. *(Minor defense-in-depth gaps noted in Signal S2: `\x7f` DEL char, synthetic `alsa_input.*.monitor` / `bluez_input.*.monitor`, and whitespace/newline `executable`.)* |
| Full-Spectrum 48 kHz DSP, Onset & Sidelobe Isolation | `UKSLMap.md` §5, `Standards.md` §2, `ksl02_stage1_remap1.md` | **PASS** | `RealFFT(2048)` matches exact 1025-bin direct DFT within `2.17e-11` (`hann`) / `3.36e-11` (`rect`) in `1.423 ms` median (`1.672 ms` full `analyze()`). Clean isolation and 1-frame onset + cooldown enforcement across `45 Hz` sub-bass and `8 kHz`, `12 kHz`, `16 kHz` highs, including simultaneous loud `50 Hz` + moderate `120 Hz` and quiet `10 kHz`. |
| Extreme-Amplitude Fault Resilience & Overflow Safety | `Standards.md` §2, `ksl02_stage1_map.md` §2, `auditor_invariants.md` §1 | **FAIL** | **Signal S1:** Extreme finite PCM spikes (`1e20`, `3.4e38`) poison `MultiBandAnalyzer` AGC/baseline for ~110–220 seconds (dead black output `kick.level = 2.48e-19`, `onset = False` even after 5 s of loud clean audio), and extreme finite float64 samples (`1e155`, `1e200`) at active window positions crash `MultiBandAnalyzer.analyze()` with `ValueError: BandSignal.raw_energy must be finite, got inf`. See §5. |
| Required Stage 1 & Stage 2 Receipts | `UKSLMap.md` §7 | **PASS** | `ksl02_stage1_map.md`, `ksl02_stage1_remap1.md`, and `ksl02_stage2_build.md` present with daily contract acceptance (2026-12-13), file inventory, benchmark metrics, fresh test outputs, and honest Bluetooth/silence caveats. |

---

## 3. Fresh Verification Command Outputs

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

============================== 51 passed in 0.85s ==============================
```

### 3.2 Boundary, AST Dependency & Isolated Import Verification
**Commands:**
```bash
cd /home/operator/Desktop/OpenRGBfanLED && git status --short && git diff --stat
cd /home/operator/Desktop/OpenRGBfanLED && stat -c "%Y %y %n" pyproject.toml UKSLMap.md Standards.md contracts/*.md src/openrgb_ring_synth/__init__.py src/openrgb_ring_synth/models.py src/openrgb_ring_synth/sdk/*.py src/openrgb_ring_synth/topology/*.py src/openrgb_ring_synth/audio/*.py tests/test_audio_*.py receipts/ksl01_*.md receipts/ksl02_*.md
```
- `git diff --stat`: empty (zero tracked files modified).
- AST import scan (`src/openrgb_ring_synth/audio/*.py`): `external=[]` across `__init__.py`, `capture.py`, `dsp.py`.
- Isolated subprocess import of `openrgb_ring_synth.audio`, `openrgb_ring_synth.audio.dsp`, `openrgb_ring_synth.audio.capture`: all exited `rc=0`, empty stdout/stderr, `threading.active_count() == 1`.

### 3.3 `RealFFT(2048)` Exact Direct DFT & Timing Sanity Check
**Observed Output (composite DC + 45/120/1000/8000/12000/16000 Hz + Nyquist signal, all 1025 positive bins, `.venv` Python 3.14.8):**
```text
RealFFT(2048, window='hann') vs exact 1025-bin direct DFT (0.80s): max_complex_err=2.165e-11 (bin 682), max_mag_err=1.190e-11
RealFFT(2048, window='rect') vs exact 1025-bin direct DFT (0.80s): max_complex_err=3.362e-11 (bin 682), max_mag_err=2.439e-11
TIMING RealFFT(2048).magnitudes: median=1.423ms mean=1.429ms p95=1.460ms
TIMING MultiBandAnalyzer(2048).analyze: median=1.672ms mean=1.674ms p95=1.695ms
```

### 3.4 Live PipeWire ~1.25 s Monitor Smoke Test
**Exact Observed Output:**
```text
Cards before: ['Name: alsa_card.pci-0000_01_00.1', 'Active Profile: off', 'Name: alsa_card.pci-0000_0c_00.1', 'Active Profile: off', 'Name: alsa_card.pci-0000_0c_00.6', 'Active Profile: output:iec958-stereo+input:analog-stereo']
Sources before:
61	alsa_output.pci-0000_0c_00.6.iec958-stereo.monitor	PipeWire	s32le 2ch 48000Hz	SUSPENDED
62	alsa_input.pci-0000_0c_00.6.analog-stereo	PipeWire	s32le 2ch 48000Hz	SUSPENDED
Command: ('parec', '--raw', '--format=float32le', '--rate=48000', '--channels=2', '--device=@DEFAULT_MONITOR@', '--latency-msec=15', '--client-name=openrgb-ring-synth', '--stream-name=sink-monitor')

Sources during:
61	alsa_output.pci-0000_0c_00.6.iec958-stereo.monitor	PipeWire	s32le 2ch 48000Hz	IDLE
62	alsa_input.pci-0000_0c_00.6.analog-stereo	PipeWire	s32le 2ch 48000Hz	SUSPENDED

Matching source-outputs during capture:
  Source Output #125
  Source: 61
  Sample Specification: float32le 2ch 48000Hz
  application.name = "openrgb-ring-synth"
  media.name = "sink-monitor"
  node.latency = "720/48000"
  target.object = "alsa_output.pci-0000_0c_00.6.iec958-stereo"
  stream.capture.sink = "true"
  media.class = "Stream/Input/Audio"

Cards during == before: True
Cards after  == before: True
Live stats (~1.25s): CaptureStats(state=<CaptureState.RUNNING: 'running'>, device='@DEFAULT_MONITOR@', frames_processed=101, reconnect_count=0, last_error=None, is_running=True)
After stop stats: CaptureStats(state=<CaptureState.STOPPED: 'stopped'>, device='@DEFAULT_MONITOR@', frames_processed=101, reconnect_count=0, last_error=None, is_running=False)
```
**Post-stop process check:**
```bash
pgrep -x parec || pgrep -x pacat || echo "NONE"
# Output: NONE
```

---

## 4. Adversarial / Challenge Test Findings

All challenge probes ran read-only inside `.venv`.

| # | Challenge Test | Outcome | Observed Result |
| --- | --- | --- | --- |
| 1A | Required device injection / mic-bypass probes (`@DEFAULT_SOURCE@`, `bluez_input.88:0E:85:58:59:F6`, `alsa_input.pci`, `--device=mic`, `" foo.monitor"`, `""`, `None`, `"monitor"`, `"foo.monitor\n--bad"`) | **PASS** | All 9 rejected (`ValueError` / `TypeError`) across `validate_monitor_device`, `build_parec_command`, and `CaptureConfig`. |
| 1B | Extended device / token bypass probes (`--foo.monitor`, `@DEFAULT_SINK@`, `@DEFAULT_SINK@.monitor`, `.monitor`, `foo.monitor\x00`, `foo\x7f.monitor`, `alsa_input.*.monitor`, `bluez_input.*.monitor`, bad `executable`) | **MINOR FINDINGS** | Control chars `< 32`, whitespace, leading `-`, `@DEFAULT_SINK@`, `.monitor`, `int`, `bytes` rejected; however `foo\x7f.monitor` (ASCII DEL), synthetic `alsa_input.*.monitor` / `bluez_input.*.monitor`, and `executable` values `"   "`, `"-parec"`, `"parec\nfoo"` were accepted (captured in **Signal S2**). |
| 2A | Odd-length / misaligned partial PCM chunks (`1, 3, 5, 7, 13, 17, 29, 63, 127, 255, 513` bytes) + `NaN` / `±Inf` / `memoryview` / `bytearray` / mono capture | **PASS** | Residual alignment exact; `NaN` / `±Inf` sanitized cleanly to `0.0`; `AudioFrame.rms`/`peak` clamped to `[0.0, 1.0]`. |
| 2B | Extreme finite PCM amplitude (`1e20`, `-1e20`, `3.4e38`) fed via `feed_pcm_bytes` + subsequent recovery on clean music | **FAIL** | **Reproduced Signal S1A:** A single `1e20` glitch hop drove `sub_raw = 1.493e+19`, `kick_raw = 7.468e+18`, poisoning `state.agc_peak` and `state.baseline`. After **5 full seconds** of clean loud `120 Hz` audio (`amp = 0.7`, `raw_energy = 0.4949`), `kick.level = 2.481e-19` and `kick.onset = False` — engine remains effectively dead/blacked out for **~110 s** (~2 min) on `1e20` and **~220 s** (~4 min) on `3.4e38` (valid `float32le`). |
| 2C | Extreme finite float64 samples (`1e155`, `1e200`) at active Hann center (`index 1024`) fed into `MultiBandAnalyzer.analyze()` | **FAIL** | **Reproduced Signal S1B:** `analyze()` crashed with `ValueError: BandSignal.raw_energy must be finite, got inf` because `_prepare_window`'s `if not math.isfinite(sq_sum)` sanitization loop checks only `math.isfinite(val)` without bounding finite overflow-inducing magnitudes. |
| 3 | Real `>5 kHz` highs response (`8 kHz`, `12 kHz`, `16 kHz`) + `45 Hz` sub-bass isolation, simultaneous adjacent-band response & cooldown stress | **PASS** | `8 kHz`, `12 kHz`, `16 kHz` all hit `highs.level = 0.9125`, `onset = True`, `onset_strength = 1.0`, zero cross-band bleed. `45 Hz` hit `sub_bass.level = 0.93`, `onset = True`, zero phantom cross-band onsets, 1-frame snap (`False, False` on sustained frames), strict `< 90 ms` cooldown suppression (`+60 ms` & `+85 ms` `False`), clean re-fire at `+95 ms` (`True`, `0.965`). Loud `50 Hz (0.8)` + moderate `120 Hz (0.2)` simultaneously detected cleanly (`kick.level = 0.923`, `kick.onset = True`). |
| 4 | `RealFFT(2048)` accuracy vs exact 1025-bin direct DFT + timing benchmark | **PASS** | Max complex error `2.165e-11` (`hann`) and `3.362e-11` (`rect`); median `1.423 ms` (`RealFFT.magnitudes`), `1.672 ms` (`MultiBandAnalyzer.analyze`). |
| 5 | Live PipeWire ~1.25 s smoke test + restartability (`start -> stop -> start -> stop`) | **PASS** | Live `stream.capture.sink = "true"`, source 61 monitor bound, mic source 62 `SUSPENDED`, 101 frames processed, zero `parec`/`pacat` leaks after `stop()`. Mock restartability passed cleanly across 2 start/stop cycles. |

---

## 5. Itemized Defects (Signals) & Routing

### Signal S1 *(Blocking — Owning Stage 1: `KSL-02 Stage 1`, Local Remap 2)*
- **Defect:** Extreme finite sample amplitudes cause (A) multi-minute AGC/baseline blackout poisoning on valid `float32le` PCM glitches (`1e20`, `3.4e38`) and (B) an unhandled `ValueError` crash in `MultiBandAnalyzer.analyze()` on overflow-inducing finite samples (`>= 1e155`).
- **Locations:**
  - `src/openrgb_ring_synth/audio/dsp.py:551-591` (`MultiBandAnalyzer._prepare_window`)
  - `src/openrgb_ring_synth/audio/dsp.py:642-695` (`MultiBandAnalyzer.analyze`)
  - `src/openrgb_ring_synth/audio/capture.py:155-182` (`decode_pcm_float32_to_mono`)
- **Concrete Evidence:**
  - **S1A (Live PCM Glitch Wedge):** Feeding a single 512-sample stereo hop of `1e20` (valid finite `float32le`) into `PipeWireMonitorCapture.feed_pcm_bytes()` drives `kick`'s `agc_peak` to `7.468e+18`. After 5.0 continuous seconds (250 hops) of clean `120 Hz` sine (`amp = 0.7`, `raw_energy = 0.4949`), `kick.level` remains `2.481021e-19` and `kick.onset` remains `False`. Under `agc_decay_s = 2.5`, AGC recovery takes `~110 seconds` for `1e20` and `~220 seconds` for `3.4e38`.
  - **S1B (Float64 Squaring Overflow Crash):** Calling `MultiBandAnalyzer().analyze([0.0]*1024 + [1e155] + [0.0]*1023, timestamp=1.0)` (or `1e200`) enters `_prepare_window`'s `if not math.isfinite(sq_sum) or not math.isfinite(peak):` fallback branch, leaves `1e155` un-clamped because `math.isfinite(1e155)` is `True`, re-overflows `sq_sum` and `mag * mag` to `inf`, and crashes with `ValueError: BandSignal.raw_energy must be finite, got inf`.
- **Suggested Direction for Stage 1 Mapping:** Define a clean, configurable finite sample amplitude clamp (e.g., `max_sample_amplitude: float = 16.0`, preserving `+24 dBFS` float headroom including the existing `amplitude = 2.5` test while preventing both float64 squaring overflow and multi-minute AGC/baseline poisoning) applied consistently in `decode_pcm_float32_to_mono` and `MultiBandAnalyzer._prepare_window` (and guard non-finite `raw_energy`/`flux` defensively if extreme `band.gain` is configured). Add deterministic regression tests verifying: (1) `1e20`, `-1e20`, `3.4e38`, `1e155`, `1e200` at active window indices never crash `analyze()` or `feed_pcm_bytes()`, and (2) clean normal audio recovers bright `level` and `onset` promptly after a `1e20` glitch hop.
- **Routing:** Return to **`KSL-02 Stage 1`** for an unattended **Local Remap 2** (strictly inside the Ultra Map contract; note that Local Remap 1 fixed a separate Hann sidelobe defect which passed verification, so this new Stage 3 Signal remains at Local Remap level rather than Ultra escalation).

### Signal S2 *(Minor Defense-in-Depth Hardening — Owning Stage 1: `KSL-02 Stage 1`, bundle into Local Remap 2)*
- **Defect:** Incomplete control-character, input-prefix, and `executable` token validation in `capture.py`.
- **Locations:**
  - `src/openrgb_ring_synth/audio/capture.py:86-91` (`_validate_cli_token`) and `capture.py:108-115` (`validate_monitor_device`): checks `ord(ch) < 32` instead of `not ch.isprintable()`, accepting ASCII DEL (`\x7f`) and C1 control chars (e.g., `validate_monitor_device("foo\x7f.monitor")` succeeds). Also accepts synthetic input-prefixed names (`"alsa_input.*.monitor"`, `"bluez_input.*.monitor"`); explicitly rejecting `alsa_input.` / `bluez_input.` prefixes tightens the Zero Audio Hijacking guard.
  - `src/openrgb_ring_synth/audio/capture.py:137-138, 353-354` (`build_parec_command` / `CaptureConfig`): accepts whitespace-only, leading-dash, and newline-containing `executable` strings (`"   "`, `"-parec"`, `"parec\nfoo"`).
- **Routing:** Bundle cleanly into **`KSL-02 Stage 1` Local Remap 2** alongside Signal S1 with regression tests.

### Non-Blocking Observations (Informational Only)
- `capture.py:538-570` (`PipeWireMonitorCapture.stop()`): Does not clear `_residual`, `_ring`, or `_pending_samples` on clean `stop()` (unlike `_reset_pipeline_and_publish_disconnect()` on error/EOF), so restarting an existing `PipeWireMonitorCapture` instance via `stop()` → `start()` carries over prior ring/residual state. Clearing pipeline state on clean `stop()` or `start()` would make restarts even cleaner.
- `capture.py:48` (`CaptureState.ERROR`): Defined in the enum as a public lifecycle value, though `PipeWireMonitorCapture` always auto-reconnects via `RECONNECTING` (matching `Standards.md` zero-crash recovery).

---

## 6. Explicit Unverified Boundaries

- **Live Bluetooth Headset A2DP Retention:** **Unverified live on hardware during this audit** — no `bluez_card.*` Bluetooth headset was connected on the host (`pactl list cards` showed only the 3 PCI ALSA cards). Live `pactl list source-outputs` verified `stream.capture.sink = "true"` bound strictly to output monitor source `61` while mic source `62` stayed `SUSPENDED` and all card profiles remained unchanged. Re-verify live A2DP retention when the `soundcore Q20i` headset is connected (Ultra Stage 3).
- **Live Non-Silent PipeWire Audio Playback:** The host output sink was silent (`rms=0.0`, `is_silent=True`, `frames_processed=101`) during the ~1.25 s live smoke test; full-spectrum tonal isolation and onset detection were verified deterministically offline across `45 Hz`–`16 kHz`.
- **Downstream Subsystems & Live OpenRGB Hardware:** `KSL-03` (compositor/presets), `KSL-04` (integrated loop/mapper/Web UI), Ultra Stage 3 whole-build checks, and live OpenRGB SDK Server (`127.0.0.1:6742`) LED output remain outside KSL-02 scope and unverified here.

---

## 7. Final Verdict

**FAIL** — KSL-02 exhibits strong architecture, clean modularity, strict file-boundary and Stage 1 remap adherence, zero external runtime dependencies, exact fast `RealFFT(2048)` (`2.17e-11` error, `1.42 ms` median), clean `45 Hz`–`16 kHz` onset/sidelobe isolation, clean live PipeWire monitor capture (`stream.capture.sink = "true"`, zero leaked `parec` processes), and `51/51` fresh passing unit tests. However, adversarial extreme-amplitude testing uncovered **Signal S1** (blocking): valid `float32le` `1e20` / `3.4e38` PCM glitches poison `MultiBandAnalyzer` AGC/baseline for ~2–4 minutes of dead black output, and finite overflow-inducing samples (`1e155`, `1e200`) at active Hann window positions crash `MultiBandAnalyzer.analyze()` with `ValueError: BandSignal.raw_energy must be finite, got inf`.

**Action Required:** Route **Signal S1** (and bundled minor hardening **Signal S2**) to **`KSL-02 Stage 1`** for **Local Remap 2** (`receipts/ksl02_stage1_remap2.md`) → `KSL-02 Stage 2` implementation + regression tests → fresh `KSL-02 Stage 3` re-audit.
