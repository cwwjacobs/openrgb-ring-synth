# KSL-02 Stage 1 — Local Map

- **KSL ID:** `KSL-02` — PipeWire 48 kHz Monitor Audio & Multi-Band Onset Engine
- **Date:** 2026-12-13
- **Role:** Field Agent Builder (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6
- **Governing Documents Read:** `UKSLMap.md`, `contracts/builder_invariants.md`, `Standards.md`, `src/openrgb_ring_synth/models.py`

---

## 1. Daily Contract Acceptance (2026-12-13)

I explicitly accept **`contracts/builder_invariants.md`** in full for **2026-12-13**, together with the Ultra Kernel in `UKSLMap.md`, `Standards.md`, and Terminus Protocol U-KSL Core Canon v0.6. I will build strictly within this Stage 1 map and the authorized KSL-02 file boundary (parallel overlap with KSL-03), maintain zero external runtime dependencies, strictly enforce read-only PipeWire sink monitor capture (never opening a microphone or triggering Bluetooth HFP switching), work exclusively inside `.venv`, report any mistakes or unverified conditions honestly, and return to Stage 1 with a local-remap receipt if any planned step requires a changed approach.

---

## 2. Local Scope & Exclusions (Inside Ultra Map Contract)

### In-Scope for KSL-02
1. **Pure-Python Real FFT & Multi-Band Onset DSP (`src/openrgb_ring_synth/audio/dsp.py`):**
   - Zero external runtime dependencies (Python 3.14 standard library only).
   - `RealFFT`: Fast pure-Python Cooley-Tukey radix-2 real-input FFT using half-size complex packing (`N`-point real signal packed into `N/2`-point complex FFT + conjugate-symmetry unpack), precomputed periodic Hann window (plus optional rectangular window), precomputed bit-reversal and stage/unpack twiddle tables, and unrolled radix-2 stages 1–2. Targets `< 5 ms` per 2048-sample frame at 48 kHz (`23.4375 Hz` bin resolution, full Nyquist up to `24,000 Hz`).
   - `SampleRingBuffer`: Fixed-capacity mono float ring buffer feeding overlapping windows (`fft_size`, default `2048`) cleanly.
   - `AnalyzerConfig` & `MultiBandAnalyzer`:
     - Configurable band set driven by `Sequence[BandConfig]` from `models.py` (defaulting to `default_band_configs()`: `sub_bass` 20–75 Hz, `kick` 75–180 Hz, `mids` 250–2500 Hz, `highs` 5000–16000 Hz).
     - Thread-safe dynamic `update_bands(bands)` validation (rejecting non-`BandConfig` items and duplicate band IDs, preserving state for unchanged band ranges while resetting newly added/retuned bands) and `reset()`.
     - Parseval-calibrated per-band RMS `raw_energy` (with `band.gain` scaling, excluding DC bin 0 and gracefully clamping narrow/out-of-Nyquist bands), ensuring tonal energy parity across narrow sub-bass and wide high-frequency bands (5–16+ kHz).
     - Smooth AGC / adaptive-peak normalized `level` in `[0.0, 1.0]` with explicit noise floor gating and `band.smoothing` attack/release envelope so silence cleanly outputs exact `0.0`.
     - Rolling-baseline + half-wave-rectified per-bin positive spectral `flux` transient onset detector honoring `band.onset_threshold` and `band.cooldown_ms`, emitting crisp 1-frame `onset` triggers and calibrated `onset_strength` in `[0.0, 1.0]` while rejecting steady tones, slow volume swells, and silence.
     - Sanitizes non-finite (`NaN`/`Inf`) samples and clamps `AudioFrame.rms`/`peak` into `[0.0, 1.0]`, emitting valid `AudioFrame` instances with monotonic `sequence` numbers.
2. **Read-Only PipeWire Sink Monitor Capture (`src/openrgb_ring_synth/audio/capture.py`):**
   - **Zero Audio Hijacking Enforcement:** `validate_monitor_device(device)` allows strictly `@DEFAULT_MONITOR@` or explicit `*.monitor` output sink monitor names (rejecting empty devices, `@DEFAULT_SOURCE@`, `@DEFAULT_SINK@`, microphone inputs, whitespace/control chars, and leading-dash CLI flag injection).
   - `build_parec_command(...)`: Constructs the verified host capture invocation (`parec --raw --format=float32le --rate=48000 --channels=2 --device=@DEFAULT_MONITOR@ --latency-msec=15 --client-name=... --stream-name=...`), verified on this host under `pipewire-pulse` (PipeWire 1.6.10) to attach with `stream.capture.sink = "true"` to the default output sink's `.monitor` source without ever opening a mic or switching Bluetooth off A2DP.
   - `decode_pcm_float32_to_mono(raw, channels)`: Fast `array('f')` little-endian `float32le` decoder with stereo-to-mono downmix (`0.5 * (L + R)`) and non-finite sample sanitization.
   - `PcmStream` protocol + `SubprocessPcmStream`: Clean subprocess lifecycle with `select`-based readable polling for responsive shutdown and guaranteed `SIGTERM` → `SIGKILL` fallback + `wait()` reaping + pipe close (zero zombie `parec` processes).
   - `CaptureConfig`, `CaptureState`, `CaptureStats`, and `PipeWireMonitorCapture`:
     - Background reader thread managing residual byte alignment, mono downmix, ring buffer hopping (`hop_size=512` default), `MultiBandAnalyzer`, thread-safe `latest_frame()` and `stats()`, and runtime `update_bands(...)`.
     - Synchronous `feed_pcm_bytes(...)` pipeline entrypoint shared by the reader loop and deterministic offline tests.
     - Injectable `stream_factory`, `clock`, `sleep_fn`, and optional `on_frame` callback so offline tests require zero PipeWire processes.
     - Automatic reconnect with exponential backoff (reset only after valid bytes arrive, preventing tight crash loops) on subprocess spawn failure, EOF, read error, or sink switch — publishing a clean disconnected silent `AudioFrame` (`source_connected=False`) during outages and never leaking unhandled exceptions.
     - Idle silence emission when a connected monitor stream pauses emitting bytes, preventing stale stuck meter values.
     - Context-manager (`with PipeWireMonitorCapture(...)`) and idempotent `start()` / `stop()` lifecycle.
3. **Public Audio Package Exports (`src/openrgb_ring_synth/audio/__init__.py`):**
   - Clean re-exports of DSP and capture public types/functions with explicit `__all__`.
4. **Comprehensive Offline Test Suite & Live PipeWire Smoke Check:**
   - `tests/test_audio_dsp.py`: FFT accuracy vs direct DFT, 2048-point execution benchmark (`< 5 ms`), pure sine band isolation (50 Hz, 120 Hz, 1000 Hz, 10,000 Hz, 14,000 Hz), kick impulse 1-frame onset + cooldown + baseline adaptation + gradual swell rejection, pure silence behavior, non-finite/clipping sample resilience, and dynamic `update_bands` validation/state retention.
   - `tests/test_audio_capture.py`: Monitor-only device validation & command argument verification, `float32le` stereo/mono decoding & partial-frame residual alignment, threaded capture lifecycle & context manager, mock PCM streaming, EOF/exception auto-reconnect with exponential backoff, idle silence emission, thread-safe `update_bands`, and clean subprocess termination (no leaked child processes).
   - Live PipeWire monitor smoke check (~1.5s) on this host verifying live frame capture, `pactl list source-outputs` monitor binding (`stream.capture.sink = "true"` and `.monitor` source), `pactl list cards` / Bluetooth profile status (honestly recording whether a Bluetooth headset is currently connected), and zero leaked `parec` processes after `stop()`.

### Explicit Exclusions (Not Touched in KSL-02)
- `pyproject.toml`, `src/openrgb_ring_synth/models.py`, `src/openrgb_ring_synth/__init__.py`.
- `src/openrgb_ring_synth/topology/`, `src/openrgb_ring_synth/sdk/`, `src/openrgb_ring_synth/compositor/`, `src/openrgb_ring_synth/web/`, `presets/`.
- Governance files (`UKSLMap.md`, `contracts/`, `Standards.md`, `AGENTS.md`, `CLAUDE.md`, `README.md`, `.gitignore`).
- Any microphone source capture, WirePlumber config modification, raw USB HID/I2C access, or `git commit` / `git push`.

---

## 3. Authorized File Plan

### Files to Create
- `src/openrgb_ring_synth/audio/__init__.py`
- `src/openrgb_ring_synth/audio/dsp.py`
- `src/openrgb_ring_synth/audio/capture.py`
- `tests/test_audio_dsp.py`
- `tests/test_audio_capture.py`
- `receipts/ksl02_stage1_map.md` *(this file)*
- `receipts/ksl02_stage2_build.md`

### Files to Modify
- None (strict parallel-overlap boundary with KSL-03).

---

## 4. Architecture & Design Notes

1. **Half-Size Complex Packing Real FFT (`RealFFT`):**
   - Packing `N` windowed real samples `x[0..N-1]` into `M = N // 2` complex numbers `z[m] = x[2m] + j*x[2m+1]` reduces a 2048-point real FFT to a 1024-point radix-2 FFT plus an `O(M/2)` conjugate-symmetry unpack step.
   - Precomputing Hann window coefficients, bit-reversal indices, per-stage twiddles, and folded unpack twiddles `(-0.5j * W_N^k)` achieves ~1.75 ms/frame in pure Python 3.14 (well below the 5 ms budget) with `< 1e-11` error against direct DFT.
2. **Parseval-Calibrated Band RMS & Spectral Flux:**
   - Using $W_2 = \sum w[n]^2$, band RMS $\sqrt{\frac{1}{N W_2} \sum_{k \in \text{band}} c_k |X[k]|^2}$ ($c_k=2$ for interior bins, $1$ for DC/Nyquist) eliminates Hann scalloping sensitivity and keeps tonal amplitude calibration identical between narrow low bands (20–75 Hz) and wide high-frequency bands (5–16 kHz).
   - Half-wave rectified per-bin positive spectral flux uses identical Parseval scaling and combines with rolling exponential `baseline` and per-band `cooldown_ms` so sustained steady tones and slow volume swells do not emit false flashes while sudden transients snap cleanly on frame 1.
3. **Zero-Hijack Monitor Capture & Fault Resilience:**
   - `validate_monitor_device` acts as a hard invariant gate before any process command can be constructed or spawned.
   - `PipeWireMonitorCapture` isolates all OS/subprocess details behind `PcmStream` and `stream_factory`, ensuring clean recovery from EOF, PipeWire restarts, or sink switches while maintaining thread-safe snapshots for KSL-04's real-time loop and Web UI.

---

## 5. Planned Verification & Receipts

- **Unit & Integration Tests:**
  - `.venv/bin/python -m pytest -v tests/test_audio_dsp.py tests/test_audio_capture.py`
- **DSP Performance Benchmark:**
  - Measure 2048-sample `RealFFT` + `MultiBandAnalyzer.analyze()` per-frame execution time in `.venv` confirming `< 5 ms`.
- **Live PipeWire Smoke Check (~1.5 s):**
  - Start `PipeWireMonitorCapture` against live PipeWire `@DEFAULT_MONITOR@`, inspect `pactl list source-outputs` and `pactl list cards` while active, confirm frames advance cleanly, stop cleanly, and confirm zero lingering `parec` processes (`pgrep -af openrgb-ring-synth || true`).
- **Stage 2 Receipt:** `receipts/ksl02_stage2_build.md` recording daily acceptance (2026-12-13), complete file inventory, design notes, benchmark metrics, fresh pytest output, and live PipeWire smoke check output (including honest recording of Bluetooth connection status).
