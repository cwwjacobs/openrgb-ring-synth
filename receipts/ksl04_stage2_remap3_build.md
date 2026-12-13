# KSL-04 Stage 2 — Local Remap 3 Build Receipt

- **KSL ID:** `KSL-04` — Integrated Engine Loop, Interactive LED Ring Mapper & Local Web UI
- **Date:** 2026-12-13
- **Role:** Field Agent Builder (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6
- **Owning Remap Map:** `receipts/ksl04_stage1_remap3.md`
- **Signals Addressed:** `KSL04-S1`, `KSL04-S2`, `KSL04-S3`, `KSL04-S4`, `KSL04-S5` (from `receipts/ksl04_stage3_audit.md`)

---

## 1. Daily Contract Acceptance (2026-12-13)

I explicitly reaffirm acceptance of **`contracts/builder_invariants.md`** in full for **2026-12-13**, together with the Ultra Kernel in `UKSLMap.md`, `Standards.md`, and Terminus Protocol U-KSL Core Canon v0.6. All fixes were implemented strictly within `receipts/ksl04_stage1_remap3.md`, maintained zero external runtime dependencies (`dependencies = []`), preserved all earlier receipts and KSL-01..KSL-03 modules untouched, and were verified fresh inside `.venv`.

---

## 2. Modified Files & Mapped Signal Resolution

| File | Signals Resolved | Summary of Changes |
| --- | --- | --- |
| `src/openrgb_ring_synth/engine.py` | `KSL04-S1`, `KSL04-S5` | Added monotonic `self._sdk_epoch` under `self._lock`, incremented on `enter_mapper`, `exit_mapper`, `probe_mapper`, `set_blackout`, and `set_topology`. Captured `epoch` in `step()` and verified `self._sdk_epoch == expected_epoch and self._mode is EngineMode.LIVE and not self._compositor.blackout_enabled` inside `_push_frame_to_sdk()` under `_sdk_lock` (and matching epoch/mode guards inside `_push_mapper_probe_to_sdk()` and `_push_blackout_to_sdk()`, plus guarding `sdk_pushed` updates in `enter_mapper`/`probe_mapper`). Enforced consistent mismatched-`"id"` and unknown-key rejection in `save_preset()` and unknown top-level key rejection in `add_layer()`. |
| `src/openrgb_ring_synth/web/api.py` | `KSL04-S2`, `KSL04-S3`, `KSL04-S5` | Separated `except KeyError` (`exc.args[0]`) from `except FileNotFoundError` (`str(exc)`) so missing presets return a human-readable 404 message instead of errno `"2"`. Added strict RFC 8259 `_reject_json_constant` (`parse_constant=...`) in `_parse_json_body` and `allow_nan=False` in `ApiResponse.to_json_bytes`. Added wrapper-key validation on `POST /api/v1/layers` when `"layer"` wrapper object is provided. |
| `src/openrgb_ring_synth/web/ws.py` | `KSL04-S3` | Added strict RFC 8259 `_reject_json_constant` (`parse_constant=...`) in `WebSocketHub._handle_text_message` catching `(json.JSONDecodeError, ValueError)` cleanly to emit strict JSON `{"type":"error","error":"Invalid JSON message"}`. Added `allow_nan=False` to `WebSocketConnection.send_json` and `WebSocketHub._broadcast_loop`. |
| `src/openrgb_ring_synth/web/static/components/bandMeters.js`, `src/openrgb_ring_synth/web/static/app.js` | `KSL04-S4` | Stored all 6 band slider inputs, readout spans, and debounce clear hooks in `meterRefs`. Updated `setBands(bands, presetId)` to synchronize `hzEl` and all 6 sliders/readouts (`low_hz`, `high_hz`, `gain`, `onset_threshold`, `cooldown_ms`, `smoothing`), forcing synchronization and canceling stale debounce timers on preset switch while skipping an actively focused slider (`document.activeElement === field.input`) on same-preset updates. Updated `app.js` to pass `state.preset.id`. |
| `tests/test_engine.py` | `KSL04-S1` | Added `test_stale_inflight_live_frame_never_overwrites_mapper_probe_or_blackout` verifying both `LIVE` vs `probe_mapper` and `LIVE` vs `set_blackout(True)` interleavings directly over `MockOpenRGBServer`. |
| `tests/test_web_api.py` | `KSL04-S2`, `KSL04-S3`, `KSL04-S5` | Added `test_missing_preset_returns_human_readable_404_not_errno`, `test_strict_rfc8259_json_rejects_nan_and_infinity_rest_and_ws`, and `test_validation_consistency_save_preset_id_and_add_layer_unknown_keys`. |

### Preservation Check
- Earlier receipts (`receipts/ksl04_stage1_map.md`, `receipts/ksl04_stage1_remap1.md`, `receipts/ksl04_stage1_remap2.md`, `receipts/ksl04_stage2_build.md`, `receipts/ksl04_stage3_audit.md`) were NOT modified.
- All KSL-01..KSL-03 modules (`models.py`, `__init__.py`, `topology/*`, `sdk/*`, `audio/*`, `compositor/*`, `presets/*.json`) were NOT modified (`git diff --stat` shows only `pyproject.toml | 6 ++++++`).

---

## 3. Fresh Verification Outputs

### 3.1 Full Repository `pytest` Suite
**Command:**
```bash
cd /home/operator/Desktop/OpenRGBfanLED && .venv/bin/python -m pytest -v
```
**Output (Exit Code `0`):**
```text
platform linux -- Python 3.14.8, pytest-9.2.0, pluggy-1.7.0 -- /home/operator/Desktop/OpenRGBfanLED/.venv/bin/python
collected 222 items
...
============================= 222 passed in 3.76s ==============================
```

### 3.2 Focused KSL-04 Suite (Including All Remap #3 Regression Tests)
**Command:**
```bash
cd /home/operator/Desktop/OpenRGBfanLED && .venv/bin/python -m pytest -v tests/test_engine.py tests/test_web_api.py tests/test_cli.py
```
**Output (Exit Code `0`):**
```text
collected 33 items
tests/test_engine.py (6 tests, incl. test_stale_inflight_live_frame_never_overwrites_mapper_probe_or_blackout) PASSED
tests/test_web_api.py (13 tests, incl. KSL04-S2, KSL04-S3, KSL04-S5 regression tests) PASSED
tests/test_cli.py (14 tests) PASSED
============================== 33 passed in 1.01s ==============================
```

### 3.3 Frontend ES Module Syntax (`node --check`) & `bandMeters.js` Synchronization Smoke Check
**Commands:**
```bash
cd /home/operator/Desktop/OpenRGBfanLED && for js in src/openrgb_ring_synth/web/static/*.js src/openrgb_ring_synth/web/static/components/*.js; do node --check "$js" && echo "JS_OK: $js"; done
```
**Output (Exit Code `0`):**
```text
JS_OK: src/openrgb_ring_synth/web/static/api.js
JS_OK: src/openrgb_ring_synth/web/static/app.js
JS_OK: src/openrgb_ring_synth/web/static/components/bandMeters.js
JS_OK: src/openrgb_ring_synth/web/static/components/layerStack.js
JS_OK: src/openrgb_ring_synth/web/static/components/mapperPanel.js
JS_OK: src/openrgb_ring_synth/web/static/components/presetBar.js
JS_OK: src/openrgb_ring_synth/web/static/components/ringPreview.js
JS_OK: src/openrgb_ring_synth/web/static/components/statusBar.js
JS_OK: src/openrgb_ring_synth/web/static/components/themePanel.js
```
**Node ES Module `createBandMeters` Preset-Switch Sync Verification (Exit Code `0`):**
```text
BAND_METERS_SYNC_CHECK: PASS
```
(Verified all 6 slider `<input>` values and numeric readout spans sync immediately on preset switch when band IDs & names match, while actively focused inputs are preserved during same-preset refreshes.)
