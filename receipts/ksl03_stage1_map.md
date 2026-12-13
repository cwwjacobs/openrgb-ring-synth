# KSL-03 Stage 1 — Local Map

- **KSL ID:** `KSL-03` — Modular Layer Engine, `AudioComet` & Zero-Bleed Compositor
- **Date:** 2026-12-13
- **Role:** Field Agent Builder (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6
- **Governing Documents Read:** `UKSLMap.md`, `contracts/builder_invariants.md`, `Standards.md`, `src/openrgb_ring_synth/models.py`, `src/openrgb_ring_synth/topology/geometry.py`, `src/openrgb_ring_synth/topology/store.py`

---

## 1. Daily Contract Acceptance (2026-12-13)

I explicitly accept **`contracts/builder_invariants.md`** in full for **2026-12-13**, together with the Ultra Kernel in `UKSLMap.md`, `Standards.md`, and Terminus Protocol U-KSL Core Canon v0.6. I will build strictly within this Stage 1 map and the authorized KSL-03 file boundary, preserve quality/modularity/standardization, maintain zero external runtime dependencies inside `.venv`, never weaken checks, report any mistakes or limits honestly, and return to Stage 1 with a local-remap receipt if any planned step requires a changed approach.

---

## 2. Local Scope & Exclusions (Inside Ultra Map Contract)

### In-Scope for KSL-03
1. **Pluggable Layer Architecture (`src/openrgb_ring_synth/compositor/base.py` & `registry.py`):**
   - `LayerPixel(color: RgbColor, intensity: float)` and sparse `LayerOutput` container preserving exact locked base hue separate from normalized intensity `[0.0, 1.0]` so brightness scaling never drifts hue.
   - Standardized UI-ready parameter metadata schemas (`ParamType`, `ParamSchema`, `LayerTypeInfo`) with strict type/range/enum validation (explicitly rejecting `bool` for numeric params and rejecting `NaN`/`Inf`) and JSON-serializable `to_dict()` descriptors so KSL-04's Web UI can dynamically render layer controls straight from the registry.
   - `EffectLayer` abstract base class (`layer_type`, `metadata`, `spec`, `params`, `update_spec(...)`, `reset()`, `render(dt, audio_frame, topology) -> LayerOutput`) plus safe zone-resolution and validation helpers.
   - `LayerRegistry` supporting registration (with duplicate guard and optional overwrite), unregistration, lookup, instantiation, spec validation, and full metadata listing (`describe_all()`), plus `create_default_registry()` pre-populated with all built-in layers.
2. **Modular Built-In Effect Layers (individual modules + `layers.py` facade):**
   - **`SolidLayer` (`solid`, `solid_layer.py`):** Locked discrete color across `spec.zone_id`; optional brightness-only modulation by `spec.band_id` using `min_brightness` and `audio_reactivity` (`floor = 1.0 - audio_reactivity * (1.0 - min_brightness)`, `intensity = floor + (1.0 - floor) * level`). Never shifts hue.
   - **`AudioCometLayer` (`audio_comet_layer.py`, `audio_comet`):** Ring-aware circular comet built directly on `topology/geometry.py` (`resolve_zone_rings`, `logical_order`, `trailing_distance`, `angular_distance`) with seamless `0 <-> N-1` modulo wrap-around in both CW (`+1`) and CCW (`-1`) directions, linear non-wrapping fallback for `is_ring=False`, and customizable parameters:
     - `base_speed` (`0.0..10.0` rev/s; `0.0` allowed for pure onset-spawned comets)
     - `direction` (`1` CW / `-1` CCW)
     - `comet_count` (`0..8` evenly spaced orbiting base comets, e.g. `1`, or `2` for 180° opposing, or `0` for spawn-only)
     - `tail_length` (`0.05..0.95` fraction of ring with crisp normalized exponential brightness falloff to exact `0.0` — pure brightness decay, zero hue shift)
     - `head_width` (`0.25..4.0` LED units with smooth sub-LED leading transition across ring seams)
     - `spawn_on_hit` (`bool`), `max_spawned` (`0..16`), `spawn_speed` (`0.05..10.0` rev/s), `spawn_revolutions` (`0.25..4.0`)
     - `speed_kick` (`0.0..10.0` rev/s surge on onset/energy) + `speed_drag` (`0.1..20.0` exponential decay back to `base_speed`)
     - `tail_punch` (`0.0..2.0` temporary tail length and brightness energy boost on `band_id`)
     - `flip_on_hit` (`bool` orbit direction reversal on onset)
   - **`BandFlashLayer` (`band_flash_layer.py`, `band_flash`):**
     - Exact **1-frame instant attack snap** to peak intensity when `spec.band_id` fires `onset=True` or rising-edge crosses `trigger_level > 0.0`.
     - Configurable `hold_ms`, crisp strictly monotonic `decay_ms` (`decay_curve`) fading purely toward `#000000` (zero hue shift), optional `velocity_scale`, and `pattern` in `("full", "dual_opposite", "alternating")`.
   - **`SparkleLayer` (`sparkle_layer.py`, `sparkle`):**
     - Crisp single-LED accent pops across `spec.zone_id` triggered by `spec.band_id` (`highs` onset bursts + continuous shimmer above `min_level`), configurable `density`, `decay_ms`, `min_level`, optional deterministic `seed` parameter, and injectable `random.Random` for reproducible tests.
   - `layers.py`: clean facade re-exporting `SolidLayer`, `AudioCometLayer`, `BandFlashLayer`, `SparkleLayer`, and `BUILTIN_LAYERS`.
3. **Zero-Bleed Compositor Engine (`src/openrgb_ring_synth/compositor/engine.py`):**
   - `apply_intensity_and_gamma(color, intensity, gamma)` applying `brightness_cap`, `master_brightness`, and perceptual `gamma` in a single floating-point pass (preserving exact base ratios at `gamma=1.0`, preserving `color.with_gamma(gamma)` ratios across all intensities, and preserving pure primary hue ratios with zero double-quantization drift).
   - `CompositedFrame` returning both `preview_colors` (pre-gamma sRGB UI preview) and `led_colors` (post-gamma OpenRGB hardware output), plus `winning_layers` provenance.
   - `ZeroBleedCompositor` evaluating enabled layers in stack order onto a `topology.total_leds` unmixed slot buffer (`slot_color`, `slot_intensity`, `slot_layer_id`) — making cross-layer RGB channel mixing **impossible by construction**:
     - `BlendMode.REPLACE`: active pixels (`alpha > replace_cutoff` and `brightness_cap > 0`) cleanly replace the destination slot with `(pixel.color, alpha * brightness_cap)`.
     - `BlendMode.FADE_BLACK`: strict fade-through-black V-curve across `fade_black_midpoint` (default `0.5`) when overriding a distinct non-black hue (`alpha < midpoint` attenuates underlying hue cleanly toward `#000000` with zero upper hue; `alpha == midpoint` hits exact `#000000`; `alpha > midpoint` rises upper hue cleanly out of `#000000` with zero lower hue).
     - Live atomic `set_preset(...)`, `update_layer(...)`, `update_layer_params(...)`, `set_master_brightness(...)`, `set_gamma(...)`, `set_blackout(...)`, and `reset()`.
4. **Preset Persistence & Starter Presets (`src/openrgb_ring_synth/compositor/presets.py` & `presets/*.json`):**
   - `PresetStore` with strict path-traversal-safe `preset_id` validation, atomic JSON save (`tempfile.mkstemp` + `flush` + `os.fsync` + `os.replace`), load (with filename-to-ID integrity & registry layer validation), list, exists, delete, duplicate, and topology-compatibility warning helper.
   - Standalone `save_preset_file` / `load_preset_file` helpers.
   - Three thoughtfully tuned starter presets saved in `presets/`:
     1. `presets/ice-comet-bass-flash.json` (*Ice Comet + Bass Flash*)
     2. `presets/dual-counter-comet.json` (*Dual Counter-Comet*)
     3. `presets/ring-split-halo.json` (*Ring Split: Hub Base + Halo Bass*)
5. **Comprehensive Deterministic `pytest` Suite:**
   - `tests/test_layers.py`
   - `tests/test_compositor.py`
   - `tests/test_presets.py`

### Explicit Exclusions & Strict Parallel File Boundary (Not Built or Touched in KSL-03)
- Do **not** touch `pyproject.toml`, `src/openrgb_ring_synth/models.py`, `src/openrgb_ring_synth/topology/`, `src/openrgb_ring_synth/sdk/`, `src/openrgb_ring_synth/audio/`, `src/openrgb_ring_synth/web/`, `UKSLMap.md`, `Standards.md`, `contracts/`, or KSL-01/KSL-02 files.
- Zero external runtime dependencies (Python 3.14 stdlib only).
- No `git commit` or `git push`.

---

## 3. Authorized File Plan

### Files to Create
- `src/openrgb_ring_synth/compositor/__init__.py`
- `src/openrgb_ring_synth/compositor/base.py`
- `src/openrgb_ring_synth/compositor/registry.py`
- `src/openrgb_ring_synth/compositor/solid_layer.py`
- `src/openrgb_ring_synth/compositor/audio_comet_layer.py`
- `src/openrgb_ring_synth/compositor/band_flash_layer.py`
- `src/openrgb_ring_synth/compositor/sparkle_layer.py`
- `src/openrgb_ring_synth/compositor/layers.py`
- `src/openrgb_ring_synth/compositor/engine.py`
- `src/openrgb_ring_synth/compositor/presets.py`
- `presets/ice-comet-bass-flash.json`
- `presets/dual-counter-comet.json`
- `presets/ring-split-halo.json`
- `tests/test_layers.py`
- `tests/test_compositor.py`
- `tests/test_presets.py`
- `receipts/ksl03_stage2_build.md`

### Files to Modify
- None outside the newly created files above (`presets/.gitkeep` and `src/openrgb_ring_synth/compositor/.gitkeep` remain untouched).

---

## 4. Architecture & Zero-Bleed Invariant Design Notes

1. **Hue-Intensity Separation (No Hue Drift):**
   - Every `EffectLayer.render()` emits sparse `LayerOutput` entries containing `LayerPixel(color=RgbColor, intensity=float)` where `color` is the exact unscaled locked hex color and `intensity` is in `[0.0, 1.0]`.
   - Even within a single layer (e.g., multiple overlapping comets on one ring), overlapping contributions select max intensity / highest-intensity pixel rather than summing or averaging RGB channels.
2. **Structural Zero-Bleed Compositing:**
   - The compositor buffer holds strictly a single `(slot_color, slot_intensity, slot_layer_id)` per physical LED.
   - `BlendMode.REPLACE` replaces the slot cleanly when `alpha > replace_cutoff`.
   - `BlendMode.FADE_BLACK` transitions between distinct non-black hues strictly through `#000000` at `fade_black_midpoint` (`0.5`): `0 < alpha < 0.5` scales only the underlying hue toward black; `alpha == 0.5` produces exact `BLACK`; `alpha > 0.5` scales only the overriding hue out of black.
   - Final output applies `master_brightness` and `gamma` in one floating-point pass, yielding both `preview_colors` (`gamma = 1.0`) and `led_colors` (`preset.gamma`).
3. **Ring-Aware Geometry Reuse:**
   - All ring-aware layers delegate zone selection and wrap-around distance calculations directly to KSL-01's `resolve_zone_rings`, `logical_order`, `trailing_distance`, and `angular_distance`.
   - Missing `zone_id` in a swapped topology degrades gracefully to `LayerOutput.empty()` during real-time rendering without crashing the loop, while `check_preset_topology` surfaces unresolved zone warnings explicitly.
4. **KSL-04 UI Ergonomics:**
   - `LayerRegistry.describe_all()` produces self-describing JSON metadata (types, labels, ranges, steps, enum choices, units, defaults) so the Web UI can render controls for both built-in and custom registered layers without hardcoding layer logic.

---

## 5. Planned Local Verification & Receipts

- **Verification Command:**
  ```bash
  cd /home/operator/Desktop/OpenRGBfanLED && .venv/bin/python -m pytest -v tests/test_layers.py tests/test_compositor.py tests/test_presets.py
  ```
- **Test Coverage Plan:**
  - `tests/test_layers.py`:
    - `LayerPixel` / `LayerOutput` validation & hue-intensity separation.
    - `SolidLayer` locked color + brightness-only `min_brightness`/`audio_reactivity` modulation.
    - `AudioCometLayer` circular wrap-around continuity across `N-1 -> 0` (CW) and `0 -> N-1` (CCW), `comet_count=2` 180° opposition, exponential monotonic tail falloff, `spawn_on_hit` + `max_spawned` + `base_speed=0`, `speed_kick` + `speed_drag` decay, `tail_punch`, `flip_on_hit`, linear zone fallback, and `update_spec` phase preservation.
    - `BandFlashLayer` exact 1-frame onset attack snap, `hold_ms` plateau, strictly monotonic `decay_ms` fade to `#000000`, re-trigger mid-decay, `trigger_level` rising-edge crossing, and `full`/`dual_opposite`/`alternating` patterns.
    - `SparkleLayer` `min_level` gating, onset burst + sustained shimmer pops, decay to `#000000`, and deterministic `seed` / injected `random.Random` reproducibility.
    - Custom `EffectLayer` plugin registration, lookup, metadata serialization, and duplicate guard in `LayerRegistry`.
  - `tests/test_compositor.py`:
    - **Zero cross-hue bleed invariant proof:** Exhaustive sweep across `alpha in [0.0..1.0]` for cool blue-ice (`#38A6FF`) + neon-green (`#39FF14`) AND deep red (`#FF1E3C` / `#FF0000`) + neon-green (`#39FF14` / `#00FF00`) under BOTH `BlendMode.REPLACE` and `BlendMode.FADE_BLACK`, proving every non-black pixel strictly matches Layer A's or Layer B's hue ratios and NEVER produces hybrid purple/pink/teal/yellow bleed.
    - `FADE_BLACK` exact `#000000` zero-crossing at midpoint and smooth attenuation/rise halves.
    - Per-layer `brightness_cap`, `master_brightness`, and `gamma` (`preview_colors` vs `led_colors`) verification.
    - Live preset swap, live `update_layer` / `update_layer_params`, atomic failure rollback, blackout, disabled layers, and custom plugin rendering inside `ZeroBleedCompositor`.
  - `tests/test_presets.py`:
    - Loading & validating all 3 shipped starter JSON presets (`ice-comet-bass-flash`, `dual-counter-comet`, `ring-split-halo`) through `PresetStore` and rendering them cleanly against `create_default_halo2_topology()` with zero bleed.
    - Atomic JSON persistence round-trip (`save`, `load`, `list_ids`, `list_presets`, `duplicate`, `delete`), path-traversal rejection, corrupt JSON rejection, ID-mismatch rejection, and zero leftover `.tmp` files.
- **Stage 2 Receipt:** `receipts/ksl03_stage2_build.md` recording daily acceptance, full created/modified file inventory, design notes, any local remaps, and exact fresh `pytest` command + full output.
