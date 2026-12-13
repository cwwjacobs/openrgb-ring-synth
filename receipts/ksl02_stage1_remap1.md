# KSL-02 Stage 1 — Local Remap 1 (`ksl02_stage1_remap1`)

- **KSL ID:** `KSL-02` — PipeWire 48 kHz Monitor Audio & Multi-Band Onset Engine
- **Date:** 2026-12-13
- **Role:** Field Agent Builder (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6
- **Parent Map:** `receipts/ksl02_stage1_map.md`

---

## 1. Daily Contract Acceptance (2026-12-13)

I reaffirm explicit acceptance of **`contracts/builder_invariants.md`** for **2026-12-13**, together with the Ultra Kernel in `UKSLMap.md`, `Standards.md`, and U-KSL Core Canon v0.6. Per U-KSL Stage Discipline, rather than applying an unplanned fix in Stage 2, I returned to KSL-02 Stage 1 to map this DSP correction before modifying code.

---

## 2. What Failed (Observed in Stage 2 Verification)

Fresh execution of `.venv/bin/python -m pytest -v tests/test_audio_dsp.py tests/test_audio_capture.py` passed 48/50 tests and failed 2 parametrized isolation checks:

1. `tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_pure_sine_tones_isolate_expected_band[50.0-sub_bass]`
   - On a pure `50 Hz` (`amp = 0.8`, `rms = 0.5657`) sine wave, `sub_bass` (`20–75 Hz`, bins `1..3`) measured `raw_energy = 0.565`, while the adjacent `kick` band (`75–180 Hz`, bins `4..7`) received `raw_energy = 0.01348` (`2.38%`, `-32.4 dB`) from the edge of the 2048-point Hann window main/first sidelobe at bin 4 (`Δk = 1.87` bins).
   - Because `kick`'s independent `agc_peak` started at `agc_min_reference = 0.08` and `onset_min_energy = 0.005`, that `-32.4 dB` adjacent-band Hann leakage was amplified to `kick.level = 0.155` and fired a **phantom cross-band onset** (`kick.onset = True`, `onset_strength = 0.50`).
2. `tests/test_audio_dsp.py::TestMultiBandAnalyzer::test_pure_sine_tones_isolate_expected_band[120.0-kick]`
   - Symmetrically, a pure `120 Hz` sine wave leaked `0.00750` (`1.33%`, `-37.5 dB`) across the `75 Hz` boundary into `sub_bass` bin 3, inflating `sub_bass.level = 0.086` and firing a phantom `sub_bass.onset = True`.

---

## 3. Mapped Design Change (Local Stage 1 Update)

Update `AnalyzerConfig` and `MultiBandAnalyzer` in `src/openrgb_ring_synth/audio/dsp.py` to model **band-local adjacent-bin Hann sidelobe rejection**:

1. Add `sidelobe_rejection: float = 0.035` (`>= 0.0`, default `-29.1 dB`, sitting cleanly above Hann's `-31.5 dB` boundary sidelobe) and `sidelobe_guard_bins: int = 3` (`>= 0`) to `AnalyzerConfig`.
2. For each configured band `[start_bin, end_bin]`, compute the Parseval-scaled RMS energy `neighbor_energy` of the immediately adjacent exterior guard bins (`max(1, start_bin - guard) .. start_bin - 1` and `end_bin + 1 .. min(nyquist_bin, end_bin + guard)`).
3. Derive a band-local dynamic floor:
   - `effective_floor = max(cfg.noise_floor, neighbor_energy * cfg.sidelobe_rejection)`
   - `effective_onset_min = max(cfg.onset_min_energy, neighbor_energy * cfg.sidelobe_rejection)`
4. Apply `effective_floor` to `instant_level` normalization (gating adjacent Hann sidelobe leakage cleanly to `0.0` while preserving honest physical `raw_energy`) and apply `effective_onset_min` to the band's onset gate so loud sub-bass drops cannot fire phantom `kick` onsets (and vice versa).
5. **Crucial acoustic property:** Because guard bins are strictly local (`±3` bins around each band boundary), heavy energy in `sub_bass` (`20–75 Hz`) produces zero guard floor in distant bands (`mids` `250–2500 Hz`, `highs` `5000–16000 Hz`), preserving full sensitivity to quiet hi-hats during loud bass drops.
6. Add a regression test in `tests/test_audio_dsp.py` explicitly verifying:
   - Loud pure `50 Hz` and `120 Hz` tones do NOT trigger phantom adjacent-band `onset`s.
   - A simultaneous quiet `10,000 Hz` hi-hat layered under a loud `50 Hz` sub-bass tone still detects cleanly in `highs`.

---

## 4. Why This Remap Remains Strictly Inside the Ultra Map

- **Required Outputs & Handoffs Unchanged:** Preserves 48 kHz 2048-point Hann FFT, exact `models.py` contracts (`AudioFrame`, `BandSignal`, `BandConfig`), zero external runtime dependencies, and all KSL-02 public APIs.
- **File Scope Unchanged:** Touches only `src/openrgb_ring_synth/audio/dsp.py`, `tests/test_audio_dsp.py`, and `receipts/ksl02_*.md` inside the authorized KSL-02 boundary.
- **Acceptance Checks Strengthened (Never Weakened):** Existing isolation assertions remain unchanged (`other.level < 0.05` and `other.raw_energy < target.raw_energy * 0.05`), and new assertions explicitly verify zero phantom cross-band onsets and simultaneous quiet hi-hat detection under loud sub-bass.
