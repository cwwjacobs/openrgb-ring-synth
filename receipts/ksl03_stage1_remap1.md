# KSL-03 Stage 1 — Local Remap #1 Receipt

- **KSL ID:** `KSL-03` — Modular Layer Engine, `AudioComet` & Zero-Bleed Compositor
- **Date:** 2026-12-13
- **Role:** Field Agent Builder (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6 (Failure Ladder Step 2 — Local Remap)
- **Triggering Audit Receipt:** `receipts/ksl03_stage3_audit.md` (Verdict: FAIL on Signal S1, bundled with Signal S2)
- **Preserved Receipts:** `receipts/ksl03_stage1_map.md`, `receipts/ksl03_stage2_build.md`, `receipts/ksl03_stage3_audit.md` (all retained untouched)

---

## 1. Daily Contract Acceptance (2026-12-13)

I explicitly reaffirm acceptance of **`contracts/builder_invariants.md`** in full for **2026-12-13**, together with the Ultra Kernel in `UKSLMap.md`, `Standards.md`, and Terminus Protocol U-KSL Core Canon v0.6.

---

## 2. What Failed (From `receipts/ksl03_stage3_audit.md`)

1. **Signal S1 (Blocking — Trailing Newline Bypass in `validate_preset_id` / `PresetStore`):**
   - In `src/openrgb_ring_synth/compositor/presets.py`, `_PRESET_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")` anchored the end with `$` instead of `\Z`.
   - Because Python's `re` engine allows `$` to match immediately before a trailing `\n`, `validate_preset_id("evil\n")` succeeded, enabling `PresetStore.save()`, `load()`, `duplicate()`, `delete()`, and `list_ids()` to accept newline-embedded preset IDs and write filenames such as `'evil\n.json'`.
2. **Signal S2 (Bundled Minor Hardening — Incomplete Abstract Subclasses in `LayerRegistry.register`):**
   - In `src/openrgb_ring_synth/compositor/registry.py`, `LayerRegistry.register()` checked only `if layer_cls is EffectLayer:` and did not check `inspect.isabstract(layer_cls)`.
   - Consequently, registering an incomplete custom `EffectLayer` subclass missing `render()` or `reset()` succeeded at registration time and deferred `TypeError` until `create()`.

---

## 3. Why This Correction Stays Strictly Inside `UKSLMap.md`

- Does **not** alter KSL-03's required outputs, handoff contracts, acceptance checks, the Ultra Kernel, or the Intra KSL set.
- Hardens only two existing KSL-03 source files (`src/openrgb_ring_synth/compositor/presets.py` and `src/openrgb_ring_synth/compositor/registry.py`) and expands deterministic regression tests in two existing KSL-03 test files (`tests/test_presets.py` and `tests/test_layers.py`) — all strictly inside KSL-03's authorized parallel file boundary and maintaining zero external runtime dependencies (Python 3.14 stdlib only).
- Preserves all valid KSL-03 modules (`base.py`, `solid_layer.py`, `audio_comet_layer.py`, `band_flash_layer.py`, `sparkle_layer.py`, `layers.py`, `engine.py`, `__init__.py`), all 3 starter presets (`presets/*.json`), `tests/test_compositor.py`, and all prior receipts (`ksl03_stage1_map.md`, `ksl03_stage2_build.md`, `ksl03_stage3_audit.md`) completely untouched.

---

## 4. Exact Mapped Code & Test Changes

### File 1: `src/openrgb_ring_synth/compositor/presets.py`
1. Anchor `_PRESET_ID_RE` strictly with `\A...\Z`:
   `_PRESET_ID_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")`.
2. In `validate_preset_id(preset_id: str) -> str`, explicitly reject any ASCII control character (`\n`, `\r`, `\x00`, etc.) and check `_PRESET_ID_RE.fullmatch(preset_id) is None`.
3. In `PresetStore.list_ids()`, use `_PRESET_ID_RE.fullmatch(stem)` so any pre-existing stray file on disk with a trailing newline in its stem is also excluded from listed IDs.
4. Verify all `PresetStore` mutators and accessors (`preset_path`, `save`, `load`, `exists`, `delete`, `duplicate`, `save_preset_file`, `load_preset_file`) reject `"evil\n"`, `"evil\r"`, `"evil\r\n"`, and `"a\nb"` with `ValueError`.

### File 2: `src/openrgb_ring_synth/compositor/registry.py`
1. Import stdlib `inspect`.
2. In `LayerRegistry.register()`, replace `if layer_cls is EffectLayer:` with `if inspect.isabstract(layer_cls):` raising `TypeError` immediately for both `EffectLayer` directly and any incomplete abstract `EffectLayer` subclass missing `render()` or `reset()`.

### File 3: `tests/test_presets.py`
1. Add newline & control-character regression cases (`"evil\n"`, `"valid\n"`, `"evil\r"`, `"evil\r\n"`, `"a\nb"`, `"a\x00b"`) to `test_preset_id_rejects_path_traversal_and_invalid_slugs`.
2. Add an explicit regression test confirming `PresetStore.save()`, `load()`, `duplicate()`, and `delete()` all reject `"evil\n"` / `"evil\r"` / `"a\nb"` with `ValueError` (creating zero files on disk), and `list_ids()` ignores any stray newline-embedded `.json` file on disk.

### File 4: `tests/test_layers.py`
1. Add a regression test confirming `LayerRegistry.register()` immediately raises `TypeError` for `EffectLayer` directly AND for an incomplete custom `EffectLayer` subclass missing `render()` (and one missing `reset()`).

---

## 5. Planned Verification & Stage 2 Remap Receipt

- Run fresh:
  ```bash
  cd /home/operator/Desktop/OpenRGBfanLED && .venv/bin/python -m pytest -v tests/test_layers.py tests/test_compositor.py tests/test_presets.py
  ```
- Verify zero non-stdlib imports across `src/openrgb_ring_synth/compositor/`.
- Record exact command, verbatim fresh output, and file change summary in `receipts/ksl03_stage2_remap1_build.md`.
- Hand off to Stage 3 Auditor for KSL-03 re-audit.
