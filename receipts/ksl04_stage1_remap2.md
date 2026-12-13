# KSL-04 Stage 1 — Local Remap 2

- **KSL ID:** `KSL-04`
- **Date:** 2026-12-13
- **Role:** Field Agent Builder (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6
- **Daily Contract Acceptance (2026-12-13):** Reaffirmed in full (`contracts/builder_invariants.md`, `UKSLMap.md`, `Standards.md`).

---

## 1. What Failed
Running `.venv/bin/python -m pytest -v` produced `215 passed, 3 failed` — all 3 failures isolated in `tests/test_engine.py`:
1. `test_end_to_end_bass_impulse_and_hihat_zero_bleed_over_mock_sdk`:
   - `_is_scaled_hue(RgbColor(5, 52, 133), RgbColor(56, 166, 255), 2.2)` returned `False` even though `apply_intensity_and_gamma(RgbColor(56, 166, 255), 0.7438, 2.2) == RgbColor(5, 52, 133)` (exact 0-error match). The helper averaged the inverse-gamma estimate across all non-zero channels, where the tiny quantized `r=5` channel amplifies 8-bit rounding noise under `(r/255)**(1/2.2)`.
2. `test_mapper_mode_probes_topology_save_and_resume_live` and `test_engine_live_mutations_presets_layers_bands_and_clean_lifecycle`:
   - Read `MockOpenRGBServer.get_zone_colors(0, 1)` immediately after fire-and-forget `RGBCONTROLLER_UPDATEZONELEDS` TCP pushes without synchronizing via `MockOpenRGBServer.wait_for_updates(...)`, racing against `MockOpenRGBServer`'s background TCP receiver thread.

## 2. Mapped Fix (What Changed)
Update `tests/test_engine.py` only (no production code changes needed):
1. Fix `_is_scaled_hue` to infer `alpha` from the dominant (highest-magnitude) channel of `base` (minimizing 8-bit inverse-gamma quantization noise) and verify all three channels `(r, g, b)` against `apply_intensity_and_gamma(base, alpha, gamma)` (keeping strict `0 == 0` checks on zero channels of `base` and tight ±1 channel quantization tolerance).
2. Synchronize fire-and-forget TCP pushes against `MockOpenRGBServer` using `server.wait_for_updates(prev_count + 1, timeout=1.0)` (accounting for initial `UPDATEMODE` + `UPDATEZONELEDS` packets via checking updated count before reading `server.get_zone_colors(0, 1)`).

## 3. Why This Remap Remains Strictly Inside the Ultra Map
- Does not weaken any check or alter any KSL required output, handoff, acceptance check, Ultra Kernel invariant, or KSL boundary.
- Makes zero-bleed hue verification mathematically exact and eliminates asynchronous TCP socket test races deterministically.
