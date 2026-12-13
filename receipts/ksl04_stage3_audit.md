# KSL-04 Stage 3 — Audit & Verification Receipt

- **KSL ID:** `KSL-04` — Integrated Engine Loop, Interactive LED Ring Mapper & Local Web UI
- **Date:** 2026-12-13
- **Role:** Field Agent Auditor (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6
- **Audited Receipts:** `receipts/ksl04_stage1_map.md`, `receipts/ksl04_stage1_remap1.md`, `receipts/ksl04_stage1_remap2.md`, `receipts/ksl04_stage2_build.md`
- **Governing Documents Read:** `UKSLMap.md`, `contracts/auditor_invariants.md`, `contracts/builder_invariants.md`, `Standards.md`
- **Verdict:** **FAIL** (Route to **KSL-04 Stage 1 — Local Remap**)

---

## 1. Daily Contract Acceptance (2026-12-13)

I explicitly accept **`contracts/auditor_invariants.md`** in full for **2026-12-13**, together with the Ultra Kernel in `UKSLMap.md`, `contracts/builder_invariants.md`, `Standards.md`, and Terminus Protocol U-KSL Core Canon v0.6. I audited Stage 2 adherence to the Stage 1 map first, executed fresh `pytest` and adversarial challenge checks inside `.venv`, made **zero edits** to production source code, configs, or tests, and report every discovered defect and unverified boundary honestly.

---

## 2. Stage 2 Adherence Check (First Gate)

| Check Area | Governing Source | Result | Evidence |
| --- | --- | --- | --- |
| Authorized File Scope & Preservation of KSL-01..KSL-03 | `receipts/ksl04_stage1_map.md` §2–§3, `builder_invariants.md` §2 | **PASS** | `git diff --stat` shows ONLY `pyproject.toml` modified (+6 lines: `[project.scripts]` and `[tool.setuptools.package-data]`). File timestamps (`find src presets tests receipts -printf ...`) confirm all KSL-01..KSL-03 files (`models.py`, `__init__.py`, `topology/*`, `sdk/*`, `audio/*`, `compositor/*`, `presets/*.json`, and all `ksl01_*`/`ksl02_*`/`ksl03_*`/`ultra_stage1_approval.md` receipts) are dated `<= 15:25:42`, strictly prior to KSL-04 Stage 1 kickoff (`15:29:28`). Only authorized KSL-04 files were created. |
| Zero External Runtime Dependencies & `.venv` Discipline | `receipts/ksl04_stage1_map.md` §2, `builder_invariants.md` §4, `Standards.md` §1 | **PASS** | `pyproject.toml` retains `dependencies = []`. `.venv/bin/pip list` contains only `openrgb-ring-synth` (editable), `pytest` (`9.2.0`) + pytest deps (`iniconfig`, `packaging`, `pluggy`, `Pygments`), and `pip`. Fresh AST import check across all 7 new Python files (`engine.py`, `cli.py`, `__main__.py`, `web/{__init__,ws,api,server}.py`) verified `non_stdlib = []` for every file. |
| Localhost-Only Control Surface & Static Path Safety | `builder_invariants.md` §3, `Standards.md` §4, `receipts/ksl04_stage1_map.md` §4 | **PASS** | `validate_localhost_host`, `LocalWebServer`, and `cli.py` (`--host` and `--openrgb-host`) strictly reject `0.0.0.0`, `::`, `192.168.1.10`, `example.com`, `127.0.0.2`, `0:0:0:0:0:0:0:0`, `localhost.evil.com`, `[::1]`, and `""`. `resolve_static_file` + raw TCP checks block `/../UKSLMap.md`, `/%2e%2e/UKSLMap.md`, `/%2e%2e%2fpyproject.toml`, `/static/../../etc/passwd`, null-byte paths (`%00`, `\x00`), backslash escapes, and symlink escapes outside `web/static/`. |
| Zero Audio Hijacking & OpenRGB SDK Boundary | `UKSLMap.md` Kernel #2 & #4, `builder_invariants.md` §3 | **PASS** | `RingSynthEngine` and `cli.py` route audio strictly through KSL-02 `CaptureConfig` / `validate_monitor_device` (`@DEFAULT_MONITOR@` default; microphone sources rejected with exit code `2`) and drive LEDs exclusively through KSL-01 `OpenRGBClient` in Direct mode (`127.0.0.1:6742` default) with offline preview fallback and reconnect recovery. |
| Web UI Modularity, Standardization & Customizability | `UKSLMap.md` Kernel #1, `Standards.md` §4, `receipts/ksl04_stage1_map.md` §2.3 | **FAIL (Partial — UI Sync Defect S4)** | Architecture & modular design are strong: clean `index.html` shell (no inline HTML monolith, no external CDNs, zero `innerHTML`), semantic CSS design tokens in `tokens.css` (`--bg-*`, `--surface-*`, `--border-*`, `--text-*`, `--accent-*`, `--radius-*`, `--space-*`) with 3 switchable themes (*Obsidian Ice*, *Midnight Crimson*, *Phosphor Studio*) + accent override + comfortable/compact density persisted in `localStorage`, 9 pure ES modules passing `node --check`, and `layerStack.js` dynamically driven from `registry.describe_all()` (verified via custom `AuditPulseLayer` plugin drop-in). **However**, `components/bandMeters.js` (`setBands`, lines 179–193) fails to synchronize the 6 tuning slider inputs/readouts when switching between presets sharing the same band IDs & names (**Signal KSL04-S4**). |
| Engine Concurrency & SDK Output Authority | `receipts/ksl04_stage1_map.md` §2.1 & §4.5 | **FAIL (Race Defect S1)** | Lock separation between `_lock` and `_sdk_lock` prevents REST/WS stalls, and rapid concurrent preset switching passed with 0 errors/deadlocks. **However**, `step()` releases `_lock` before calling `_push_frame_to_sdk()` without an epoch/mode guard inside `_sdk_lock`, allowing an in-flight `LIVE` frame to overwrite a `MAPPER` probe (or `BLACKOUT`) on OpenRGB SDK and leave hardware permanently out of sync with `MAPPER` mode (**Signal KSL04-S1**). |
| REST API & RFC 6455 WebSocket Schema Discipline | `UKSLMap.md` §6, `Standards.md` §4, `receipts/ksl04_stage1_map.md` §2.2 | **FAIL (API/JSON Defects S2, S3, S5)** | Core RFC 6455 framing (masking `1002`, RSV `1002`, fragmented control `1002`, bad UTF-8 `1007`, oversized `1009`, pipelined `rbufsize=0`, fragmentation reassembly, RST resilience, 0 leaked threads) and core REST CRUD/type validation (`bool` rejection, `413` oversized body, `405` + `Allow`, zero-bleed blend enforcement) pass strongly. **However**: (1) `POST /api/v1/presets/{missing}/activate` returns `404 {"error": "2", "code": "not_found"}` due to `exc.args[0]` on OS `FileNotFoundError` (**Signal KSL04-S2**); (2) non-RFC 8259 JSON `NaN` is accepted in unknown REST keys and echoed back raw over WebSocket as `b'{"type":"pong","ts":NaN}'` (**Signal KSL04-S3**); (3) `PUT /api/v1/presets/{id}` metadata-only payloads silently ignore mismatched `"id"` while full payloads reject it, and `POST /api/v1/layers` silently ignores unknown keys unlike `PATCH` (**Signal KSL04-S5**). |
| Required Receipts & Local Remap Trail | `UKSLMap.md` §7, `builder_invariants.md` §2 | **PASS** | `receipts/ksl04_stage1_map.md`, `receipts/ksl04_stage1_remap1.md`, `receipts/ksl04_stage1_remap2.md`, and `receipts/ksl04_stage2_build.md` are present with 2026-12-13 daily contract acceptance, remap rationales, file inventory, and honest unverified notes. |

---

## 3. Fresh Verification Command Outputs

### 3.1 Full Repository `pytest` Suite
**Exact Command:**
```bash
cd /home/operator/Desktop/OpenRGBfanLED && .venv/bin/python -m pytest -v
```
**Result (Fresh Run, Exit Code `0`):**
```text
platform linux -- Python 3.14.8, pytest-9.2.0, pluggy-1.7.0 -- /home/operator/Desktop/OpenRGBfanLED/.venv/bin/python
cachedir: .pytest_cache
rootdir: /home/operator/Desktop/OpenRGBfanLED
configfile: pyproject.toml
testpaths: tests
collected 218 items
...
============================= 218 passed in 3.43s ==============================
```

### 3.2 AST Stdlib-Only Import Audit, ES Module `node --check`, and CLI Help
**Exact Command:**
```bash
cd /home/operator/Desktop/OpenRGBfanLED && .venv/bin/python -c '...AST stdlib check across all 7 KSL-04 .py files...' && for js in src/openrgb_ring_synth/web/static/*.js src/openrgb_ring_synth/web/static/components/*.js; do node --check "$js" && echo "node --check OK: $js"; done && .venv/bin/openrgb-ring-synth --help | head -n 5
```
**Result (Exit Code `0`):**
```text
src/openrgb_ring_synth/engine.py: imports=['__future__', 'collections', 'dataclasses', 'enum', 'math', 'openrgb_ring_synth', 'pathlib', 'threading', 'time', 'typing'] non_stdlib=[]
src/openrgb_ring_synth/cli.py: imports=['__future__', 'argparse', 'collections', 'openrgb_ring_synth', 'pathlib', 'signal', 'sys', 'threading'] non_stdlib=[]
src/openrgb_ring_synth/__main__.py: imports=['__future__', 'openrgb_ring_synth'] non_stdlib=[]
src/openrgb_ring_synth/web/__init__.py: imports=['openrgb_ring_synth'] non_stdlib=[]
src/openrgb_ring_synth/web/ws.py: imports=['__future__', 'base64', 'collections', 'hashlib', 'json', 'select', 'socket', 'struct', 'threading', 'time', 'typing'] non_stdlib=[]
src/openrgb_ring_synth/web/api.py: imports=['__future__', 'collections', 'dataclasses', 'json', 'openrgb_ring_synth', 'typing', 'urllib'] non_stdlib=[]
src/openrgb_ring_synth/web/server.py: imports=['__future__', 'collections', 'http', 'mimetypes', 'openrgb_ring_synth', 'pathlib', 'socket', 'threading', 'typing', 'urllib'] non_stdlib=[]
AST STDLIB-ONLY CHECK: PASS
node --check OK: src/openrgb_ring_synth/web/static/api.js
node --check OK: src/openrgb_ring_synth/web/static/app.js
node --check OK: src/openrgb_ring_synth/web/static/components/bandMeters.js
node --check OK: src/openrgb_ring_synth/web/static/components/layerStack.js
node --check OK: src/openrgb_ring_synth/web/static/components/mapperPanel.js
node --check OK: src/openrgb_ring_synth/web/static/components/presetBar.js
node --check OK: src/openrgb_ring_synth/web/static/components/ringPreview.js
node --check OK: src/openrgb_ring_synth/web/static/components/statusBar.js
node --check OK: src/openrgb_ring_synth/web/static/components/themePanel.js
usage: openrgb-ring-synth [-h] [--host HOST] [--port PORT]
...
```

### 3.3 Dynamic Plugin Layer Extensibility & CLI `SIGTERM` Smoke
**Exact Commands & Observed Results (Exit Code `0`):**
- Registered custom `AuditPulseLayer(EffectLayer)` with `ParamSchema("duty", FLOAT)` in `LayerRegistry` → `GET /api/v1/state` exposed `"audit_pulse"` in `layer_types` with exact param schema; `POST /api/v1/layers` returned `201`; `engine.step(1/60.0)` rendered cleanly without touching compositor or API core.
- Launched `.venv/bin/python -m openrgb_ring_synth --host 127.0.0.1 --port 0 --no-audio --no-sdk` → printed `openrgb-ring-synth listening on http://127.0.0.1:21357 (ws: ws://127.0.0.1:21357/ws, preset: ice-comet-bass-flash, audio: off, sdk: off)`, responded to `SIGTERM` with exit code `0`.

---

## 4. Adversarial / Challenge Test Findings

### 4.1 Challenge 1 — Security, Localhost Bind Guard & Static Path Traversal (`PASS`)
- Verified `validate_localhost_host`, `LocalWebServer`, `cli.parse_args(["--host", ...])`, and `cli.parse_args(["--openrgb-host", ...])` reject all 9 non-localhost / invalid hosts: `0.0.0.0`, `::`, `192.168.1.10`, `example.com`, `127.0.0.2`, `0:0:0:0:0:0:0:0`, `localhost.evil.com`, `[::1]`, `""`.
- Verified symlink escape outside `static_root` raises `StaticPathError`.
- Verified raw TCP HTTP requests (bypassing client URL normalization) are blocked for all 10 traversal payloads:
  - `/../UKSLMap.md` → `400 Bad Request`
  - `/%2e%2e/UKSLMap.md` → `400 Bad Request`
  - `/%2e%2e%2fpyproject.toml` → `400 Bad Request`
  - `/static/../../etc/passwd` → `400 Bad Request`
  - `/components/../../../../../etc/passwd` → `400 Bad Request`
  - `/index.html%00.js` → `400 Bad Request`
  - `/%00` → `400 Bad Request`
  - `/..\UKSLMap.md` → `400 Bad Request`
  - `/%2e%2e%5cUKSLMap.md` → `400 Bad Request`
  - `/%252e%252e/UKSLMap.md` → `404 Not Found`
  - Direct `resolve_static_file(..., "/index.html\x00.txt")` → `StaticPathError`.

### 4.2 Challenge 2 — REST API & Payload Robustness (`DEFECTS FOUND: S2, S3, S5`)
- **Passed:**
  - Invalid/empty/non-UTF-8/non-object JSON rejected with `400`.
  - All 19 `bool`-as-int/float and non-bool-as-bool payload checks rejected with `400`.
  - All numeric `NaN`/`Infinity`/`-Infinity` values on validated engine/layer/band/preset/topology fields rejected with `400`.
  - Invalid blend modes (`"screen"`) and invalid hex colors (`"#GGGGGG"`, `"#12345"`, `"red"`, `"#ZZZZZZ"`, `"blue"`) rejected with `400`.
  - Oversized `Content-Length` (`MAX_API_BODY_BYTES + 1`) rejected with `413 Content Too Large`; negative `Content-Length` rejected with `400`.
  - `DELETE` active preset marks `dirty=True` cleanly; deleting all layers renders all-black without crash; out-of-range mapper probes and inverted `low_hz >= high_hz` rejected with `400`.
- **Failed / Defects Uncovered:**
  - `POST /api/v1/presets/does-not-exist/activate` returned `404` with `{"error": "2", "code": "not_found"}` (**Signal KSL04-S2**).
  - `PUT /api/v1/presets/nan-extra` with raw body `{"name": "X", "bogus": NaN}` returned `200 OK` (**Signal KSL04-S3**).
  - `PUT /api/v1/presets/test-mismatch` with `{"id": "other-id", "name": "Mismatch Metadata"}` returned `200 OK` and silently overwrote `"id"` (inconsistent with full-body `PUT` returning `400`); `POST /api/v1/layers` silently ignored unknown key `"bogus_field"` (**Signal KSL04-S5**).

### 4.3 Challenge 3 — RFC 6455 WebSocket Robustness (`DEFECT FOUND: S3`)
- **Passed:**
  - Handshake (`101 Switching Protocols`, RFC 6455 accept key), complete live telemetry JSON schema (`type`, `timestamp`, `mode`, `blackout`, `preset_id`, `fps_target`, `fps_measured`, `master_brightness`, `gamma`, `audio`, `sdk`, `bands`, `preview_colors`, `winning_layers`, `mapper`).
  - Masked JSON commands (`ping` → `pong`, `get_state` → `state`, invalid JSON → `error`).
  - Unmasked client frame → server closed with RFC 6455 protocol error **`1002`**.
  - Pipelined unmasked client frame in the same TCP segment as the HTTP upgrade (`rbufsize=0`) → closed with **`1002`**.
  - Non-zero RSV bits → closed with **`1002`**; fragmented control frame (`PING`, `FIN=0`) → closed with **`1002`**.
  - Invalid UTF-8 in text frame → closed with **`1007`**; oversized payload (>256 KiB) → closed with **`1009`**.
  - Fragmented valid text message (`FIN=0` + `OPCODE_CONTINUATION`) reassembled cleanly.
  - Abrupt TCP `RST` (`SO_LINGER=0`) mid-frame cleaned up dead client (`client_count` decremented to `1`) without disrupting surviving WebSocket client.
  - Shutdown with an active WebSocket client still open terminated cleanly with **0 leaked threads** (`Threads diff after shutdown: []`).
- **Failed / Defect Uncovered:**
  - Sending masked WebSocket text frame `b'{"type":"ping","ts":NaN}'` caused server to reply with invalid RFC 8259 JSON bytes `b'{"type":"pong","ts":NaN}'` (**Signal KSL04-S3**).

### 4.4 Challenge 4 — End-to-End PCM → Engine → MockOpenRGBServer, Mapper & Concurrency (`DEFECT FOUND: S1`)
- **Passed:**
  - Synthetic 50 Hz bass onset PCM → `PipeWireMonitorCapture` → `RingSynthEngine` → `MockOpenRGBServer` triggered `sub_bass` onset and neon-green (`#39FF14`) flash over real localhost TCP with **zero cross-hue bleed** against `#38A6FF`.
  - Synthetic 10 kHz hi-hat burst on `ring-split-halo` triggered `highs` level and locked `#E6F7FF` sparkles strictly on `outer_ring` (`8..23`) while `inner_ring` (`0..7`) stayed pure blue-ice with **zero bleed**.
  - `MAPPER` flow: `enter_mapper()` → `probe_mapper(single, 11, #FF0055)` → `probe_mapper(range, 2..6, #00DDFF)` → `set_topology(..., persist=True)` to temp file (verified disk round-trip) → `exit_mapper()` back to `LIVE` verified directly on `MockOpenRGBServer` TCP buffers.
  - 90 rapid concurrent preset switches + brightness mutations + 120 concurrent `get_state()` snapshots under active 60 Hz background rendering and `MockOpenRGBServer` completed with 0 exceptions, 0 deadlocks, 92 frames rendered, and 92 SDK pushes.
- **Failed / Defect Uncovered:**
  - **Deterministic concurrency race (`step()` vs `probe_mapper()`):** Pausing `step()` immediately after releasing `self._lock` and before calling `self._push_frame_to_sdk(...)` while `probe_mapper(mode="single", led_index=5, color="#FF00AA")` executes caused the stale in-flight `LIVE` frame to overwrite the `MAPPER` probe on `MockOpenRGBServer` (`wire_before[5]=#FF00AA` → `wire_after[5]=#000000`, `wire_after_lit=11`). Because `_run_loop` is paused in `MAPPER` mode, hardware stays permanently desynchronized from the `MAPPER` probe (**Signal KSL04-S1**).

---

## 5. Itemized Defect Signals (Routing to Owning Stage 1)

| Signal ID | Severity | Owning Stage 1 | Location | Concrete Defect & Required Mapped Fix Direction |
| --- | --- | --- | --- | --- |
| **KSL04-S1** | **High** | `KSL-04 Stage 1` (Local Remap) | `src/openrgb_ring_synth/engine.py` (`step`, `_push_frame_to_sdk`, `enter_mapper`, `probe_mapper`, `set_blackout`, `set_topology`) | **Stale `LIVE` frame overwrites `MAPPER` probe or `BLACKOUT` on OpenRGB SDK.** Because `step()` releases `_lock` prior to acquiring `_sdk_lock` in `_push_frame_to_sdk()`, an in-flight `LIVE` push can land on the SDK *after* `enter_mapper()`, `probe_mapper()`, or `set_blackout(True)` completes, permanently corrupting hardware output during paused `MAPPER` mode. **Fix direction:** Track a monotonic `_sdk_epoch` incremented under `_lock` on mode transitions, mapper probes, blackout assertions, and topology target changes; verify inside `_sdk_lock` (re-checking under `_lock`) that the `LIVE` frame's epoch matches `_sdk_epoch`, `mode is EngineMode.LIVE`, and `not blackout` before writing to SDK. Add a deterministic regression test in `tests/test_engine.py`. |
| **KSL04-S2** | **Medium** | `KSL-04 Stage 1` (Local Remap) | `src/openrgb_ring_synth/web/api.py:115-117` | **Missing preset activation returns `404 {"error": "2", "code": "not_found"}`.** Catching `(FileNotFoundError, KeyError)` together and taking `exc.args[0]` extracts integer `errno.ENOENT` (`2`) from OS-raised `FileNotFoundError` (e.g., `PresetStore.load()` on `POST /api/v1/presets/{missing}/activate`). **Fix direction:** Handle `KeyError` (`exc.args[0]`) separately from `FileNotFoundError` (`str(exc)` or friendly `"Preset ... not found"`), and add regression coverage in `tests/test_web_api.py`. |
| **KSL04-S3** | **Medium** | `KSL-04 Stage 1` (Local Remap) | `src/openrgb_ring_synth/web/api.py:27,58`, `src/openrgb_ring_synth/web/ws.py:174,433,458` | **Non-RFC 8259 JSON `NaN`/`Infinity` accepted in REST and echoed raw over WebSocket.** `json.loads()` without `parse_constant` accepts `NaN`/`Infinity` (e.g., `PUT /api/v1/presets/{id}` with `{"name":"X","bogus":NaN}` returned `200`, and WS `{"type":"ping","ts":NaN}` replied `b'{"type":"pong","ts":NaN}'`, breaking strict browser `JSON.parse()`). **Fix direction:** Reject non-finite JSON constants via `parse_constant` in `_parse_json_body` and `ws._handle_text_message`, and enforce `allow_nan=False` in `ApiResponse.to_json_bytes`, `WebSocketConnection.send_json`, and `WebSocketHub._broadcast_loop`. Add regression tests in `tests/test_web_api.py`. |
| **KSL04-S4** | **Medium** | `KSL-04 Stage 1` (Local Remap) | `src/openrgb_ring_synth/web/static/components/bandMeters.js:179-193` | **Web UI band tuning sliders stay stale after preset switch.** When switching between two presets sharing the same band IDs and names (`sub_bass`, `kick`, `mids`, `highs`), `setBands()` takes the `else` branch and updates only `hzEl.textContent`, leaving all 6 slider `<input>` values and readouts (`low_hz`, `high_hz`, `gain`, `onset_threshold`, `cooldown_ms`, `smoothing`) stuck at the previous preset's values. **Fix direction:** Store references to all 6 band slider inputs + readout spans in `meterRefs` and sync them (plus `hzEl`) in `setBands()` whenever bands update (guarded against active slider drag if needed). |
| **KSL04-S5** | **Low** | `KSL-04 Stage 1` (Local Remap) | `src/openrgb_ring_synth/engine.py:945-965,1173-1185` | **Minor REST input-validation inconsistencies.** (a) `PUT /api/v1/presets/{id}` with metadata-only payload `{"id": "other-id", "name": "..."}` silently overwrites `"id"` and returns `200`, whereas a full payload with mismatched `"id"` returns `400`. (b) `POST /api/v1/layers` silently ignores unknown top-level keys (e.g., `"bogus_field"`), whereas `PATCH /api/v1/layers/{id}` strictly rejects unknown keys with `400`. **Fix direction:** Reject mismatched `"id"` consistently in `save_preset` regardless of whether `"layers"`/`"bands"` are present, and validate allowed top-level layer keys in `add_layer`. |

---

## 6. Explicitly Unverified Items (Honest Reporting)

1. **Live Physical OpenRGB SDK Server (`127.0.0.1:6742`) Hardware LED Output:** All TCP protocol, Direct mode, zero-bleed, and Mapper probe assertions were executed over real localhost TCP against `MockOpenRGBServer`. Physical LED emission on `ASUS PRIME B550M-A WIFI II` + Cooler Master MF120 Halo² fans remains **unverified** in KSL-04 (scheduled for Ultra Stage 3 / Responsible Operator verification when OpenRGB GUI SDK Server is running).
2. **Integrated Live PipeWire Monitor + Bluetooth A2DP Preservation:** Audio-to-engine integration was verified deterministically with synthetic 48 kHz float32 PCM (`PipeWireMonitorCapture.feed_pcm_bytes` and injected `audio_stream_factory`). Live host `parec` + `soundcore Q20i` A2DP profile preservation with the full integrated engine + Web UI remains **unverified** here (scheduled for Ultra Stage 3).
3. **Headless / Real Browser Interactive Rendering:** All 9 ES modules passed `node --check`, static assets/MIME types/schemas were verified live over localhost HTTP, and frontend components were audited line-by-line (uncovering `KSL04-S4`), but real browser DOM execution and `<canvas>` visual inspection were not run in this audit step.

---

## 7. Final Verdict

**FAIL** — Route Signals **KSL04-S1** through **KSL04-S5** to **KSL-04 Stage 1** for a bounded Local Remap (`receipts/ksl04_stage1_remap3.md`) strictly inside the approved Ultra Map, followed by Stage 2 build + regression tests and Stage 3 re-audit.
