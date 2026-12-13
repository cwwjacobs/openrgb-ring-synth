# KSL-04 Stage 2 — Build Receipt

- **KSL ID:** `KSL-04` — Integrated Engine Loop, Interactive LED Ring Mapper & Local Web UI
- **Date:** 2026-12-13
- **Role:** Field Agent Builder (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6
- **Stage 1 Maps Executed:** `receipts/ksl04_stage1_map.md`, `receipts/ksl04_stage1_remap1.md`, `receipts/ksl04_stage1_remap2.md`

---

## 1. Daily Contract Acceptance (2026-12-13)

I explicitly accepted and upheld **`contracts/builder_invariants.md`** in full for **2026-12-13**, together with the Ultra Kernel in `UKSLMap.md`, `Standards.md`, and Terminus Protocol U-KSL Core Canon v0.6. All builds, local remaps, and verifications remained strictly inside the approved Ultra Map, preserved zero external runtime dependencies (`dependencies = []`), operated exclusively inside `.venv`, and modified zero KSL-01..KSL-03 core modules.

---

## 2. File Inventory

### Created Files
- `src/openrgb_ring_synth/engine.py` — `RingSynthEngine`, `EngineMode`, `MapperState`, `EngineConflictError`
- `src/openrgb_ring_synth/cli.py` — `openrgb-ring-synth` CLI argument parser, safety guards, runtime builder, and `SIGINT`/`SIGTERM` runner
- `src/openrgb_ring_synth/__main__.py` — `python -m openrgb_ring_synth` module entrypoint
- `src/openrgb_ring_synth/web/__init__.py` — public web transport exports
- `src/openrgb_ring_synth/web/ws.py` — pure-stdlib RFC 6455 WebSocket handshake/framing (`WebSocketConnection`) and 30 Hz telemetry `WebSocketHub`
- `src/openrgb_ring_synth/web/api.py` — decoupled versioned REST router (`ApiRouter`, `/api/v1/*`)
- `src/openrgb_ring_synth/web/server.py` — strictly localhost-only `LocalWebServer` (`ThreadingHTTPServer`, `rbufsize=0`, path-traversal-safe static resolver)
- `src/openrgb_ring_synth/web/static/index.html` — semantic studio-rack UI shell
- `src/openrgb_ring_synth/web/static/tokens.css` — semantic CSS design tokens, 3 switchable themes (*Obsidian Ice*, *Midnight Crimson*, *Phosphor Studio*), and density overrides
- `src/openrgb_ring_synth/web/static/styles.css` — responsive dark synth-rack layout driven purely by design tokens
- `src/openrgb_ring_synth/web/static/api.js` — typed REST client + auto-reconnecting WebSocket telemetry client
- `src/openrgb_ring_synth/web/static/app.js` — application coordinator, `requestAnimationFrame` telemetry renderer, toast feedback, and blackout shortcut
- `src/openrgb_ring_synth/web/static/components/statusBar.js` — audio/SDK/WS/mode/FPS status pills, master brightness, gamma, blackout toggle, theme trigger
- `src/openrgb_ring_synth/web/static/components/themePanel.js` — theme switcher, custom accent picker/reset, density selector (`localStorage` persisted)
- `src/openrgb_ring_synth/web/static/components/presetBar.js` — preset selector, Save, Duplicate/Save As, Delete, JSON Export/Import
- `src/openrgb_ring_synth/web/static/components/bandMeters.js` — live animated band energy meters, HIT onset lamps, live Hz/gain/threshold/cooldown/smoothing sliders
- `src/openrgb_ring_synth/web/static/components/ringPreview.js` — `<canvas>` dual-loop concentric Halo² ring & linear strip visualizer with click-to-probe in Mapper mode
- `src/openrgb_ring_synth/web/static/components/layerStack.js` — schema-driven layer stack editor generated directly from `registry.describe_all()`
- `src/openrgb_ring_synth/web/static/components/mapperPanel.js` — interactive Mapper Mode controls (single LED stepper, range probe, ring probe, probe color) & `RingZone`/topology editor
- `tests/test_engine.py` — end-to-end audio→compositor→MockOpenRGBServer zero-bleed tests, offline SDK recovery, Mapper mode, live mutations, and thread lifecycle tests
- `tests/test_web_api.py` — RFC 6455 accept vector, non-localhost rejection, static asset MIME & traversal rejection, full `/api/v1/*` REST matrix, and live TCP WebSocket tests
- `tests/test_cli.py` — CLI defaults, unsafe host/port/microphone rejection, and `create_runtime` smoke tests
- `receipts/ksl04_stage1_map.md`
- `receipts/ksl04_stage1_remap1.md`
- `receipts/ksl04_stage1_remap2.md`
- `receipts/ksl04_stage2_build.md`

### Modified Files
- `pyproject.toml` (+6 lines: `[project.scripts]` console entrypoint `openrgb-ring-synth = "openrgb_ring_synth.cli:main"` and `[tool.setuptools.package-data]` for `web/static/*`; `dependencies = []` unchanged).

### Unmodified KSL-01..KSL-03 Modules
- Confirmed via `git diff --stat`: zero modifications to `models.py`, `topology/*`, `sdk/*`, `audio/*`, `compositor/*`, `presets/*.json`, or `src/openrgb_ring_synth/__init__.py`.

---

## 3. Architecture & Design Notes

1. **Lock Separation for Glitch-Free UI & Real-Time Rendering (`engine.py`):**
   - `RingSynthEngine` separates `_lock` (compositor/state/telemetry) from `_sdk_lock` (OpenRGB TCP I/O) so REST API requests and 30 Hz WebSocket telemetry frames never stall if OpenRGB SDK Server is slow, offline, or reconnecting.
   - `on_audio_frame` latches transient `onset=True` hits arriving at PipeWire's 93.75 Hz hop cadence between 60 Hz render frames while sequence deduplication prevents double-triggering when rendering faster than audio hops.
   - Telemetry preserves exact per-frame `onset` truth alongside a short `hit_recent` hold window (`0.12 s`) so 30 Hz UI HIT indicators reliably register every beat.
2. **Pure-Stdlib Localhost HTTP + RFC 6455 WebSocket (`web/`):**
   - `RequestHandler.rbufsize = 0` ensures unbuffered header reading so pipelined WebSocket client frames immediately following HTTP `101 Switching Protocols` are never lost in `rfile` buffers.
   - `validate_localhost_host` strictly permits `127.0.0.1`, `localhost`, or `::1` and rejects `0.0.0.0`, `::`, and remote hosts.
   - `resolve_static_file` rejects raw/URL-encoded `..`, backslashes, null bytes, and paths resolving outside `web/static/`.
   - `LocalWebServer.stop()` closes all active WebSocket connections before `ThreadingHTTPServer.shutdown()` and joins all worker threads cleanly with zero leaked threads.
3. **Standardized, Customizable Modular UI (`web/static/`):**
   - Zero CDN or third-party dependencies; 100% pure ES modules + CSS design tokens.
   - Dynamic layer parameter controls are generated directly from `LayerRegistry.describe_all()` (`float`, `int`, nullable `int`, `bool`, `enum`, `string`), so newly registered plugin layers appear automatically without UI rewrites.
   - All DOM updates avoid `innerHTML` string injection, constructing elements safely with `document.createElement` and `textContent`.

---

## 4. Local Remaps Recorded

1. **`receipts/ksl04_stage1_remap1.md`:** `.venv/bin/pip install --no-build-isolation --no-deps -e .` failed with `BackendUnavailable: Cannot import 'setuptools.build_meta'` because `setuptools` is not installed directly in `.venv`. Remapped to standard isolated build `.venv/bin/pip install --no-deps -e .`, which succeeded cleanly and installed `.venv/bin/openrgb-ring-synth` without adding any runtime dependencies to `.venv`.
2. **`receipts/ksl04_stage1_remap2.md`:** Initial `pytest` run produced `215 passed, 3 failed` due to two test-harness issues in `tests/test_engine.py`: (a) `_is_scaled_hue` averaged inverse-gamma estimates across tiny quantized channels (`r=5`) rather than solving from the dominant channel of `base`, and (b) fire-and-forget TCP `UPDATEZONELEDS` assertions read `MockOpenRGBServer.get_zone_colors` without synchronizing via `MockOpenRGBServer.wait_for_updates(...)`. Remapped and fixed strictly in `tests/test_engine.py`; full suite subsequently passed `218 passed`.

---

## 5. Fresh Verification Commands & Outputs

### 5.1 Editable Package Refresh & CLI Entrypoint
```bash
cd /home/operator/Desktop/OpenRGBfanLED && .venv/bin/pip install --no-deps -e . && .venv/bin/openrgb-ring-synth --help
```
Output summary:
- `Successfully built openrgb-ring-synth`
- `Successfully installed openrgb-ring-synth-0.1.0`
- `.venv/bin/openrgb-ring-synth --help` printed complete CLI usage with exit code `0`.

### 5.2 Full Repository `pytest` Suite
```bash
cd /home/operator/Desktop/OpenRGBfanLED && .venv/bin/python -m pytest -v
```
Output summary:
```text
platform linux -- Python 3.14.8, pytest-9.2.0, pluggy-1.7.0 -- /home/operator/Desktop/OpenRGBfanLED/.venv/bin/python
collected 218 items
...
============================= 218 passed in 3.48s ==============================
```

### 5.3 Focused KSL-04 Suite
```bash
cd /home/operator/Desktop/OpenRGBfanLED && .venv/bin/python -m pytest -v tests/test_engine.py tests/test_web_api.py tests/test_cli.py
```
Output summary:
```text
collected 29 items
tests/test_engine.py (5 tests) PASSED
tests/test_web_api.py (10 tests) PASSED
tests/test_cli.py (14 tests) PASSED
============================== 29 passed in 0.80s ==============================
```

### 5.4 Live Ephemeral Localhost Server Smoke Check (`/`, `/api/v1/state`, `/ws`, `SIGTERM`)
Command launched `.venv/bin/openrgb-ring-synth --host 127.0.0.1 --port 0 --no-audio --no-sdk`, probed HTTP + REST + real RFC 6455 WebSocket, and sent `SIGTERM`:
```text
CLI_STARTUP: openrgb-ring-synth listening on http://127.0.0.1:10005 (ws: ws://127.0.0.1:10005/ws, preset: ice-comet-bass-flash, audio: off, sdk: off)
GET / -> 200 (2773 bytes, content-type=text/html; charset=utf-8)
GET /api/v1/state -> 200 (preset=ice-comet-bass-flash, layers=2, layer_types=4, leds=24)
WS /ws -> 101 Switching Protocols, received 2 frames (mode=live, preset=ice-comet-bass-flash, preview_leds=24, fps_measured=60.0)
CLI_SHUTDOWN: SIGTERM exit_code=0
```

### 5.5 Frontend ES Module Syntax Verification (`node --check`)
All 9 JavaScript modules (`api.js`, `app.js`, and all 7 `components/*.js`) passed `node --check` with exit code `0`.

---

## 6. Unverified / Out-of-Scope Notes (Honest Reporting)
- **Live Physical OpenRGB SDK Hardware Output:** Exercised deterministically against `MockOpenRGBServer` over real localhost TCP sockets; physical motherboard/Halo² LED emission over a running OpenRGB GUI SDK Server (`127.0.0.1:6742`) and live PipeWire Bluetooth A2DP end-to-end validation remain for Ultra Stage 3 / Responsible Operator sign-off.
- **Headless Browser DOM Execution:** ES module syntax was checked with `node --check` and all static assets/MIME types/REST/WebSocket payloads were verified live over localhost; full interactive browser rendering was not driven via headless Chromium in this KSL-04 offline build step.
