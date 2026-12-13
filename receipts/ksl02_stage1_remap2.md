# KSL-02 Stage 1 — Local Remap 2 (`ksl02_stage1_remap2`)

- **KSL ID:** `KSL-02` — PipeWire 48 kHz Monitor Audio & Multi-Band Onset Engine
- **Date:** 2026-12-13
- **Role:** Field Agent Builder (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6
- **Parent Maps:** `receipts/ksl02_stage1_map.md`, `receipts/ksl02_stage1_remap1.md`
- **Triggering Audit:** `receipts/ksl02_stage3_audit.md` (**FAIL** — Signals S1 & S2)

---

## 1. Daily Contract Acceptance (2026-12-13)

I reaffirm explicit acceptance of **`contracts/builder_invariants.md`** in full for **2026-12-13**, together with the Ultra Kernel in `UKSLMap.md`, `Standards.md`, and Terminus Protocol U-KSL Core Canon v0.6. Per U-KSL Stage Discipline, all corrections are mapped here in Stage 1 before modifying code in Stage 2, and all existing valid work and receipts (`ksl02_stage1_map.md`, `ksl02_stage1_remap1.md`, `ksl02_stage2_build.md`, `ksl02_stage3_audit.md`) are preserved untouched.

---

## 2. What Failed (Signals from `receipts/ksl02_stage3_audit.md`)

1. **Signal S1A (Blocking — Multi-Minute AGC/Baseline Blackout on Extreme Finite `float32le` PCM Glitches):**
   - Feeding a single 512-sample stereo glitch hop containing valid finite `float32le` values (`1e20`, `-1e20`, `3.4e38`) into `PipeWireMonitorCapture.feed_pcm_bytes()` drove `MultiBandAnalyzer` per-band `agc_peak` (`7.468e+18`) and `baseline` into extreme values. Under `agc_decay_s = 2.5`, clean `120 Hz` audio (`amp = 0.7`) stayed effectively blacked out (`kick.level = 2.48e-19`, `onset = False`) after 5 full seconds (~110–220 s to recover).
2. **Signal S1B (Blocking — Float64 Squaring Overflow Crash on Finite Extreme Samples):**
   - Feeding finite overflow-inducing samples (`1e155`, `1e200`) at active Hann window positions (e.g. index `1024`) into `MultiBandAnalyzer.analyze()` entered `_prepare_window`'s sanitization fallback, which checked only `math.isfinite(val)` without clamping magnitude. Subsequent `sq_sum` and `mag * mag` overflowed to `inf`, crashing with `ValueError: BandSignal.raw_energy must be finite, got inf`.
3. **Signal S2 (Minor Defense-in-Depth Hardening — Control-Char, Input-Prefix & `executable` Token Validation):**
   - `validate_monitor_device` and `_validate_cli_token` in `src/openrgb_ring_synth/audio/capture.py` checked `ord(ch) < 32` instead of `not ch.isprintable()`, permitting ASCII DEL (`\x7f`) and C1 control characters (`foo\x7f.monitor`).
   - `validate_monitor_device` allowed synthetic input-prefixed monitor names (`alsa_input.*.monitor`, `bluez_input.*.monitor`).
   - `build_parec_command` and `CaptureConfig` accepted whitespace-only, leading-dash, or newline-containing `executable` strings (`"   "`, `"-parec"`, `"parec\nfoo"`).

---

## 3. Mapped Code & Test Changes

### A. `src/openrgb_ring_synth/audio/dsp.py` (Signal S1A & S1B)
1. Define `DEFAULT_MAX_SAMPLE_AMPLITUDE: Final[float] = 16.0` (`+24 dBFS` float headroom above `1.0`) and `DEFAULT_AGC_MAX_REFERENCE: Final[float] = 1.0` (`0 dBFS` full-scale RMS reference cap).
2. Add validated parameters to `AnalyzerConfig`:
   - `max_sample_amplitude: float = DEFAULT_MAX_SAMPLE_AMPLITUDE` (`> 0.0`, `<= 1e6`)
   - `agc_max_reference: float = DEFAULT_AGC_MAX_REFERENCE` (`>= agc_min_reference`, finite)
3. Update `MultiBandAnalyzer._prepare_window`:
   - Retain zero extra per-sample overhead on clean normal frames (`abs(sample) <= max_sample_amplitude` and finite `sq_sum`/`peak`).
   - Whenever `peak > max_sample_amplitude` or `sq_sum`/`peak` is non-finite, sanitize non-finite samples to `0.0` AND clamp all finite samples into `[-max_sample_amplitude, +max_sample_amplitude]`, recomputing finite `sq_sum`, `rms`, and `peak`.
4. Update `MultiBandAnalyzer.analyze`:
   - Guard computed `raw_energy`, `flux`, and `neighbor_energy` against non-finite overflow defensively (e.g., extreme `band.gain`).
   - Bound `state.agc_peak` to `[cfg.agc_min_reference, cfg.agc_max_reference]` and cap the energy fed into rolling `state.baseline` at `cfg.agc_max_reference` so no single glitch hop can poison AGC or baseline beyond full-scale `0 dBFS` — guaranteeing normal clean audio (`amp = 0.7`) recovers bright `level` and crisp `onset` smoothly within `< 1.0 s` after a `3.4e38` / `1e20` glitch.

### B. `src/openrgb_ring_synth/audio/capture.py` (Signals S1A & S2 + Clean Restart Hygiene)
1. **Signal S1A:**
   - Add `max_sample_amplitude: float = DEFAULT_MAX_SAMPLE_AMPLITUDE` to `CaptureConfig` (propagated into `decode_pcm_float32_to_mono` and default `MultiBandAnalyzer`).
   - Update `decode_pcm_float32_to_mono(..., max_amplitude: float = DEFAULT_MAX_SAMPLE_AMPLITUDE)` to sanitize non-finite float32 values to `0.0` and clamp finite samples into `[-max_amplitude, +max_amplitude]` prior to stereo averaging.
2. **Signal S2:**
   - Harden `_validate_cli_token` and `validate_monitor_device` to reject any character where `ch.isspace() or not ch.isprintable()` (blocking ASCII DEL `\x7f` and C1 controls).
   - Explicitly reject known input-prefixed source names (`alsa_input.`, `bluez_input.`, `input.`, case-insensitively) in `validate_monitor_device`, while preserving legitimate sink monitor names (`@DEFAULT_MONITOR@`, `alsa_output.*.monitor`, `bluez_output.*.monitor`).
   - Add `_validate_executable(value, name)` shared by `build_parec_command` and `CaptureConfig`: requires non-empty `str`, `value == value.strip()`, no leading `-`, and strictly printable non-whitespace characters.
3. **Clean Restart Hygiene (Non-Blocking Audit Note):**
   - Reset `_residual`, `_ring`, `_pending_samples`, and `self._analyzer.reset(keep_sequence=True)` at the start of `PipeWireMonitorCapture.start()` so repeated `stop() -> start()` cycles begin with clean pipeline state without erasing `latest_frame()` upon `stop()`.
4. Re-export `DEFAULT_MAX_SAMPLE_AMPLITUDE` in `src/openrgb_ring_synth/audio/__init__.py`.

### C. Deterministic Regression Tests
1. **`tests/test_audio_dsp.py`:**
   - Test `1e20`, `-1e20`, `3.4e38`, `1e155`, `1e200` at active Hann center (`index 1024`) and full-window glitch frames: assert zero crashes, finite `BandSignal`/`AudioFrame` values, and prompt recovery of `kick.level` (`> 0.5`) and `kick.onset` (`True`) within `< 1.0 s` of clean `120 Hz` (`amp = 0.7`) audio.
   - Test extreme `band.gain` overflow resilience.
2. **`tests/test_audio_capture.py`:**
   - Test `decode_pcm_float32_to_mono` clamping of `1e20`, `-1e20`, `3.4e38`, `-3.4e38` to `[-16.0, +16.0]`.
   - Test `feed_pcm_bytes` recovery within `< 1.0 s` of clean `120 Hz` (`amp = 0.7`) audio immediately following a `3.4e38` stereo glitch hop.
   - Test rejection of `\x7f` (`foo\x7f.monitor`), C1 control chars (`foo\x85.monitor`), input-prefixed monitors (`alsa_input.pci.monitor`, `bluez_input.88_0E.monitor`, `input.mic.monitor`), and invalid `executable` strings (`""`, `"   "`, `"-parec"`, `"parec\nfoo"`, `" parec"`, `"parec\x7f"`).
   - Test clean pipeline reset across `stop() -> start()` restart cycle.

---

## 4. Authorized File Scope & Ultra Map Compliance

- **Files to Modify (Strictly inside KSL-02 boundary):**
  - `src/openrgb_ring_synth/audio/dsp.py`
  - `src/openrgb_ring_synth/audio/capture.py`
  - `src/openrgb_ring_synth/audio/__init__.py`
  - `tests/test_audio_dsp.py`
  - `tests/test_audio_capture.py`
- **Receipts to Create:**
  - `receipts/ksl02_stage1_remap2.md` *(this file)*
  - `receipts/ksl02_stage2_remap2_build.md`
- **Preserved Untouched:** `pyproject.toml`, `models.py`, `topology/`, `sdk/`, `compositor/`, `presets/`, all governance files, and all prior receipts (`ksl02_stage1_map.md`, `ksl02_stage1_remap1.md`, `ksl02_stage2_build.md`, `ksl02_stage3_audit.md`).
- **Ultra Map Compliance:** Zero changes to required outputs, handoffs, acceptance checks, Ultra Kernel, or KSL set; zero external dependencies added; existing tests preserved and strengthened.

---

## 5. Planned Verification

- Fresh `.venv/bin/python -m pytest -v tests/test_audio_dsp.py tests/test_audio_capture.py`
- Fresh 2048-sample DSP benchmark confirming `< 5 ms` per frame (unchanged fast-path performance)
- Fresh `git status --short` & `git diff --stat` confirming zero untouched-boundary violations
- Record all verbatim outputs in `receipts/ksl02_stage2_remap2_build.md`.
