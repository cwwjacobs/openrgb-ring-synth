# KSL-04 Stage 1 — Local Remap 3

- **KSL ID:** `KSL-04` — Integrated Engine Loop, Interactive LED Ring Mapper & Local Web UI
- **Date:** 2026-12-13
- **Role:** Field Agent Builder (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6
- **Triggering Audit Receipt:** `receipts/ksl04_stage3_audit.md` (Verdict: FAIL on Signals `KSL04-S1`..`KSL04-S5`)

---

## 1. Daily Contract Acceptance (2026-12-13)

I explicitly reaffirm acceptance of **`contracts/builder_invariants.md`** in full for **2026-12-13**, together with the Ultra Kernel in `UKSLMap.md`, `Standards.md`, and Terminus Protocol U-KSL Core Canon v0.6.

---

## 2. What Failed (Stage 3 Audit Signals)

1. **`KSL04-S1` (High — `src/openrgb_ring_synth/engine.py`):**
   - `step()` released `self._lock` before calling `self._push_frame_to_sdk(...)` without an epoch/mode/blackout guard inside `self._sdk_lock`. An in-flight `LIVE` frame could land on the OpenRGB SDK *after* `enter_mapper()`, `probe_mapper()`, or `set_blackout(True)` completed, overwriting hardware output while `MAPPER` mode paused the render loop.
2. **`KSL04-S2` (Medium — `src/openrgb_ring_synth/web/api.py`):**
   - Catching `(FileNotFoundError, KeyError)` together and taking `exc.args[0]` extracted integer `errno.ENOENT` (`2`) from OS `FileNotFoundError`, returning `404 {"error": "2", "code": "not_found"}` on missing preset activation.
3. **`KSL04-S3` (Medium — `src/openrgb_ring_synth/web/api.py`, `src/openrgb_ring_synth/web/ws.py`):**
   - `json.loads()` without `parse_constant` accepted non-RFC 8259 constants (`NaN`, `Infinity`, `-Infinity`), allowing `{"name": "X", "bogus": NaN}` on REST `PUT` and echoing invalid JSON `b'{"type":"pong","ts":NaN}'` over WebSocket. `json.dumps()` lacked `allow_nan=False`.
4. **`KSL04-S4` (Medium — `src/openrgb_ring_synth/web/static/components/bandMeters.js`):**
   - When switching between presets that share identical band IDs & names, `setBands()` updated only `hzEl.textContent`, leaving all 6 slider `<input>` values and numeric readouts (`low_hz`, `high_hz`, `gain`, `onset_threshold`, `cooldown_ms`, `smoothing`) stuck on the previous preset's values.
5. **`KSL04-S5` (Low — `src/openrgb_ring_synth/engine.py`, `src/openrgb_ring_synth/web/api.py`):**
   - `save_preset` with a metadata-only mapping silently overwrote mismatched `"id"` (inconsistent with full preset payloads raising `ValueError` -> `400`), and `add_layer` silently ignored unknown top-level keys (inconsistent with `update_layer` rejecting unknown keys).

---

## 3. Exact Mapped Fixes (Authorized Files)

### Production Source & Frontend Files to Edit
1. **`src/openrgb_ring_synth/engine.py` (`KSL04-S1`, `KSL04-S5`):**
   - Add monotonic `self._sdk_epoch: int = 0` guarded by `self._lock`, incremented under `self._lock` on `enter_mapper`, `exit_mapper`, `probe_mapper`, `set_blackout`, and `set_topology`.
   - In `step()`, capture `epoch = self._sdk_epoch` under `self._lock` and pass `expected_epoch=epoch` to `_push_frame_to_sdk(...)`.
   - Inside `_push_frame_to_sdk(...)`, after acquiring `self._sdk_lock`, re-check under `self._lock` that `self._sdk_epoch == expected_epoch and self._mode is EngineMode.LIVE and not self._compositor.blackout_enabled` before transmitting to OpenRGB SDK.
   - Apply matching `expected_epoch` guards inside `_push_mapper_probe_to_sdk(...)` (checking `self._sdk_epoch == expected_epoch and self._mode is EngineMode.MAPPER`) and `_push_blackout_to_sdk(...)` (checking `self._sdk_epoch == expected_epoch`) so no stale push can ever invert a newer transition.
   - In `save_preset(...)`, reject mismatched `"id"` consistently for both metadata-only and full mapping payloads, and reject unknown top-level keys in preset mappings.
   - In `add_layer(...)`, reject unknown top-level layer keys consistently with `update_layer(...)`.
2. **`src/openrgb_ring_synth/web/api.py` (`KSL04-S2`, `KSL04-S3`, `KSL04-S5`):**
   - Separate `except KeyError` (`exc.args[0]` if present) from `except FileNotFoundError` (`str(exc)` — human-readable, never `"2"`).
   - Add strict RFC 8259 `_reject_json_constant` (`parse_constant=...`) in `_parse_json_body(...)` rejecting `NaN`, `Infinity`, `-Infinity` with `400 Bad Request`, and pass `allow_nan=False` to `json.dumps(...)` in `ApiResponse.to_json_bytes()`.
   - In `_handle_layers` (`POST /api/v1/layers`), when `"layer"` wrapper key is present, validate that only `{"layer", "index"}` exist at wrapper level.
3. **`src/openrgb_ring_synth/web/ws.py` (`KSL04-S3`):**
   - Add strict RFC 8259 `_reject_json_constant` (`parse_constant=...`) in `WebSocketHub._handle_text_message(...)` catching `(json.JSONDecodeError, ValueError)` cleanly to emit `{"type": "error", "error": "Invalid JSON message"}`.
   - Pass `allow_nan=False` to `json.dumps(...)` in `WebSocketConnection.send_json(...)` and `WebSocketHub._broadcast_loop(...)`.
4. **`src/openrgb_ring_synth/web/static/components/bandMeters.js` & `app.js` (`KSL04-S4`):**
   - Store references to all 6 band tuning `<input>` elements, their numeric readout spans, and debounce timers in `meterRefs`.
   - In `setBands(bands, presetId = null)`, synchronize `hzEl` and all 6 slider inputs + readouts (`low_hz`, `high_hz`, `gain`, `onset_threshold`, `cooldown_ms`, `smoothing`) whenever bands update (forcing synchronization and clearing pending debounce timers on preset change, and skipping only an actively focused slider `document.activeElement === input` during same-preset updates).
   - Pass `state.preset.id` from `app.js` into `bandMeters.setBands(state.preset.bands, state.preset.id)`.

### Test Files to Edit
5. **`tests/test_engine.py`:**
   - Add deterministic interleaving regression tests proving an in-flight `step()` `LIVE` push paused between releasing `_lock` and entering `_push_frame_to_sdk()` is dropped cleanly and NEVER overwrites a concurrent `probe_mapper(...)` or `set_blackout(True)` on `MockOpenRGBServer`.
6. **`tests/test_web_api.py`:**
   - Add regression tests for:
     - `KSL04-S2`: `POST /api/v1/presets/does-not-exist/activate` returns `404` with a human-readable message (not `"2"`).
     - `KSL04-S3`: REST `NaN`/`Infinity` JSON bodies return `400`, and WebSocket `{"type":"ping","ts":NaN}` returns valid RFC 8259 JSON error (never raw `NaN`).
     - `KSL04-S5`: `PUT /api/v1/presets/{id}` rejects mismatched `"id"` on metadata-only payloads with `400`, and `POST /api/v1/layers` rejects unknown top-level keys with `400`.

### Receipts to Write
7. **`receipts/ksl04_stage2_remap3_build.md`**

---

## 4. Preservation & Ultra Map Adherence Confirmation

- **Why this correction stays strictly inside `UKSLMap.md`:** Fixes only local concurrency, JSON/HTTP error hygiene, input validation consistency, and UI slider synchronization within KSL-04's existing authorized outputs and interfaces. Does not alter any KSL required output, handoff, acceptance check, Ultra Kernel invariant, or KSL boundary, and maintains zero external runtime dependencies (`dependencies = []`).
- **Preservation guarantee:** All earlier receipts (`receipts/ksl04_stage1_map.md`, `receipts/ksl04_stage1_remap1.md`, `receipts/ksl04_stage1_remap2.md`, `receipts/ksl04_stage2_build.md`, `receipts/ksl04_stage3_audit.md`) and all KSL-01..KSL-03 modules (`models.py`, `__init__.py`, `topology/*`, `sdk/*`, `audio/*`, `compositor/*`, `presets/*.json`) remain completely untouched.

---

## 5. Planned Verification Commands
1. `cd /home/operator/Desktop/OpenRGBfanLED && .venv/bin/python -m pytest -v`
2. `for js in src/openrgb_ring_synth/web/static/*.js src/openrgb_ring_synth/web/static/components/*.js; do node --check "$js"; done`
3. Verify `git diff --stat` confirms zero modifications to KSL-01..KSL-03 modules or earlier receipts.
