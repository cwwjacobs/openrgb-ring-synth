# KSL-04 Stage 1 — Local Map

- **KSL ID:** `KSL-04` — Integrated Engine Loop, Interactive LED Ring Mapper & Local Web UI
- **Date:** 2026-12-13
- **Role:** Field Agent Builder (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6
- **Governing Documents Read:** `UKSLMap.md`, `contracts/builder_invariants.md`, `Standards.md`, `pyproject.toml`, `src/openrgb_ring_synth/models.py`, `src/openrgb_ring_synth/topology/{__init__,geometry,store}.py`, `src/openrgb_ring_synth/sdk/{__init__,client,mock_server}.py`, `src/openrgb_ring_synth/audio/{__init__,capture,dsp}.py`, `src/openrgb_ring_synth/compositor/{__init__,base,registry,engine,presets,solid_layer,audio_comet_layer,band_flash_layer,sparkle_layer}.py`, and `presets/*.json`

---

## 1. Daily Contract Acceptance (2026-12-13)

I explicitly accept **`contracts/builder_invariants.md`** in full for **2026-12-13**, together with the Ultra Kernel in `UKSLMap.md`, `Standards.md`, and Terminus Protocol U-KSL Core Canon v0.6. I will build strictly within this Stage 1 map and the authorized KSL-04 scope, preserve quality, modularity, and standardization, maintain zero external runtime dependencies (Python 3.14 stdlib only) inside `.venv`, bind all HTTP/WebSocket control surfaces strictly to localhost, never weaken checks, report any mistakes or limits honestly, and return to Stage 1 with a local-remap receipt if any planned step requires a changed approach.

---

## 2. Local Scope & Exclusions (Inside Ultra Map Contract)

### In-Scope for KSL-04
1. **Integrated Real-Time Engine (`src/openrgb_ring_synth/engine.py`):**
   - `EngineMode(str, Enum)` (`LIVE`, `MAPPER`) and immutable `MapperState` snapshot dataclass.
   - `RingSynthEngine` composing KSL-01..KSL-03 cleanly without modifying them:
     - Audio: `PipeWireMonitorCapture` (`audio`), injectable `audio_capture` or `audio_stream_factory` for 100% deterministic headless testing, plus optional `--no-audio` silent mode.
     - Compositing & Presets: `ZeroBleedCompositor`, `LayerRegistry` (`create_default_registry()`), and `PresetStore` (`compositor`).
     - Geometry & Persistence: `Topology`, `load_topology`, `save_topology`, `create_default_halo2_topology`, `logical_order` (`topology`).
     - Hardware Transport: `OpenRGBClient` (`sdk`), injectable `sdk_client`, automatic controller resolution by `topology.controller_name`, Direct mode selection, automatic offline preview fallback & reconnect backoff when SDK Server (`127.0.0.1:6742`) is offline or restarts.
   - **Onset-Preserving Audio Coupling:**
     - Latches transient `onset=True` events arriving on fast 93.75 Hz audio hops between 60 Hz render ticks (`on_audio_frame`) while deduplicating repeated audio frame sequences so a single beat never double-triggers nor gets missed between render frames.
     - Tracks short-lived `hit_recent` indicators in telemetry so 25–30 Hz WebSocket UI meters always show crisp onset flashes while preserving exact per-frame `BandSignal.onset` truth.
   - **Interactive LED Ring Mapper Mode (`MAPPER`):**
     - Pauses live animation cleanly when entering `MAPPER`.
     - Probes `"single"` LED (`0..total_leds-1`), `"range"` (inclusive `[start, end]`), explicit `"indices"`, saved `"ring"` (`ring_id`), or `"clear"` on **both** the live preview color buffer and OpenRGB SDK (`highlight_single_led` / `highlight_range` / `highlight_indices` / `blackout`) when connected.
     - Updates & atomically persists `Topology` via `save_topology` to `runtime/topology.json` (or configured path), resizing preview buffers safely and re-resolving SDK target if controller/zone changed.
     - Exits cleanly back to `LIVE` mode resuming animation.
   - **Thread-Safe Live Mutations & Snapshots:**
     - `set_blackout`, `set_master_brightness`, `set_gamma`, `set_fps`, `set_mode`, `update_bands`, `patch_band`.
     - Layer stack CRUD: `add_layer`, `update_layer`, `remove_layer`, `reorder_layers` (preserving live phase of unchanged layers).
     - Preset CRUD: `list_presets`, `activate_preset`, `save_preset`, `duplicate_preset`, `delete_preset`, `import_preset` (keeping audio analyzer bands synchronized with active preset).
     - `get_state()`, `get_telemetry()`, deterministic `step(dt=..., audio_frame=...)`, and clean `start()` / `stop()` context-manager lifecycle with zero leaked threads.

2. **Localhost HTTP + RFC 6455 WebSocket Server (`src/openrgb_ring_synth/web/`):**
   - `web/ws.py`: Pure stdlib RFC 6455 server framing & handshake (`258EAFA5-E914-47DA-95CA-C5AB0DC85B11`), mandatory client mask validation, text/ping/pong/close handling, max payload guard, and `WebSocketHub` broadcasting ~30 Hz JSON telemetry to connected clients with clean client disconnect and thread-safe teardown.
   - `web/api.py`: Clean decoupled versioned JSON REST router (`/api/v1/*`) covering:
     - `GET /api/v1/state`, `GET /api/v1/telemetry`
     - `GET /api/v1/presets`, `GET /api/v1/presets/{id}`, `POST /api/v1/presets/import`, `POST /api/v1/presets/{id}/activate`, `PUT /api/v1/presets/{id}`, `POST /api/v1/presets/{id}/duplicate`, `DELETE /api/v1/presets/{id}`
     - `POST /api/v1/layers`, `POST /api/v1/layers/reorder`, `PATCH /api/v1/layers/{id}`, `DELETE /api/v1/layers/{id}`
     - `PUT /api/v1/bands`, `PATCH /api/v1/bands/{id}`
     - `PATCH /api/v1/engine` (`master_brightness`, `gamma`, `fps`, `blackout`, `mode`)
     - `GET /api/v1/topology`, `PUT /api/v1/topology`, `POST /api/v1/mapper/probe`, `POST /api/v1/mapper/exit`
     - Strict JSON validation and accurate HTTP status codes (`200`, `201`, `400`, `404`, `405` with `Allow`, `409`).
   - `web/server.py`: `LocalWebServer` using stdlib `ThreadingHTTPServer` with `rbufsize = 0` (preventing HTTP/WS upgrade read-buffer over-reads), strict localhost-only guard (`127.0.0.1`, `localhost`, `::1` — rejects `0.0.0.0`, `::`, LAN/remote hosts), safe static asset resolution (blocks `..`, encoded `%2e%2e`, backslashes, null bytes, symlink escapes), explicit ES-module MIME types, and clean shutdown with zero leaked threads.
   - `web/__init__.py`: Public exports.

3. **Standardized, Customizable, Modular Web UI (`src/openrgb_ring_synth/web/static/`):**
   - Zero external CDN dependencies; clean separate files (no monolithic inline HTML blob):
     - `index.html`: Semantic studio-rack shell loading `tokens.css`, `styles.css`, and `<script type="module" src="/app.js">`.
     - `tokens.css`: Semantic CSS custom properties (`--bg-*`, `--surface-*`, `--border-*`, `--text-*`, `--accent-*`, `--radius-*`, `--space-*`) + 3 built-in switchable themes (*Obsidian Ice*, *Midnight Crimson*, *Phosphor Studio*) + density modes (`comfortable` / `compact`).
     - `styles.css`: Responsive dark synth-rack layout styled strictly via design tokens.
     - `api.js`: REST client + auto-reconnecting WebSocket telemetry client.
     - `app.js`: Reactive state coordinator, `requestAnimationFrame` telemetry render scheduler, toast feedback, and blackout shortcut.
     - `components/statusBar.js`: PipeWire audio pill, OpenRGB SDK pill, FPS readout, Master Brightness, Gamma, instant Blackout toggle, Theme drawer trigger.
     - `components/themePanel.js`: Theme switcher, custom accent color picker + reset, density toggle, persisted in `localStorage`.
     - `components/presetBar.js`: Instant preset switch, Save, Duplicate/Save As, Delete, JSON Export & Import.
     - `components/bandMeters.js`: Live animated band meters, crisp **HIT** onset badges, live Hz range / gain / threshold / cooldown / smoothing sliders.
     - `components/ringPreview.js`: Live `<canvas>` concentric Halo² fan ring & strip preview drawing exact `preview_colors` (works offline too), with interactive LED click-to-probe in Mapper mode.
     - `components/layerStack.js`: Dynamic schema-driven layer editor built directly from `registry.describe_all()` — add/remove/reorder/mute, locked `#RRGGBB` color picker (+ secondary color when supported), per-layer Brightness Cap slider, Zone selector, Blend Mode (`replace` / `fade_black`), Band selector, and auto-generated layer parameter controls.
     - `components/mapperPanel.js`: Enter/Exit Mapper Mode, `Prev / Next` single-LED stepper (`0..total_leds-1`), range & ring probers, probe color picker, interactive `RingZone` & `total_leds` editor, Save Topology.

4. **CLI Launcher & Package Metadata:**
   - `src/openrgb_ring_synth/cli.py`: `openrgb-ring-synth` CLI supporting `--host` (default `127.0.0.1`, localhost-only enforced), `--port` (default `8765`), `--openrgb-host` (default `127.0.0.1`), `--openrgb-port` (default `6742`), `--preset`, `--presets-dir`, `--topology`, `--audio-device`, `--telemetry-hz`, `--no-audio`, `--no-sdk`, and clean `SIGINT`/`SIGTERM` shutdown.
   - `src/openrgb_ring_synth/__main__.py`: Enables `python -m openrgb_ring_synth`.
   - `pyproject.toml`: Add `[project.scripts]` (`openrgb-ring-synth = "openrgb_ring_synth.cli:main"`) and `[tool.setuptools.package-data]` for `web/static/*` while keeping `dependencies = []`, then refresh editable install via `.venv/bin/pip install --no-build-isolation --no-deps -e .`.

5. **Comprehensive Deterministic `pytest` Suite:**
   - `tests/test_engine.py`
   - `tests/test_web_api.py`
   - `tests/test_cli.py`

### Explicit Exclusions (Not Touched in KSL-04)
- Do **not** modify KSL-01..KSL-03 core modules (`models.py`, `topology/*`, `sdk/*`, `audio/*`, `compositor/*`, `presets/*.json`, `src/openrgb_ring_synth/__init__.py`).
- Do **not** add any external runtime dependencies to `pyproject.toml`.
- Do **not** touch `UKSLMap.md`, `Standards.md`, `contracts/`, or previous KSL receipts.
- Do **not** run `git commit` or `git push`.

---

## 3. Authorized File Plan

### Files to Create
- `src/openrgb_ring_synth/engine.py`
- `src/openrgb_ring_synth/cli.py`
- `src/openrgb_ring_synth/__main__.py`
- `src/openrgb_ring_synth/web/__init__.py`
- `src/openrgb_ring_synth/web/ws.py`
- `src/openrgb_ring_synth/web/api.py`
- `src/openrgb_ring_synth/web/server.py`
- `src/openrgb_ring_synth/web/static/index.html`
- `src/openrgb_ring_synth/web/static/tokens.css`
- `src/openrgb_ring_synth/web/static/styles.css`
- `src/openrgb_ring_synth/web/static/api.js`
- `src/openrgb_ring_synth/web/static/app.js`
- `src/openrgb_ring_synth/web/static/components/statusBar.js`
- `src/openrgb_ring_synth/web/static/components/themePanel.js`
- `src/openrgb_ring_synth/web/static/components/presetBar.js`
- `src/openrgb_ring_synth/web/static/components/bandMeters.js`
- `src/openrgb_ring_synth/web/static/components/ringPreview.js`
- `src/openrgb_ring_synth/web/static/components/layerStack.js`
- `src/openrgb_ring_synth/web/static/components/mapperPanel.js`
- `tests/test_engine.py`
- `tests/test_web_api.py`
- `tests/test_cli.py`
- `receipts/ksl04_stage2_build.md`

### Files to Modify
- `pyproject.toml` (add `[project.scripts]` and `[tool.setuptools.package-data]` only; keep `dependencies = []`).

---

## 4. Architecture & Invariant Alignment Notes

1. **Zero Audio Hijacking (Ultra Kernel #2):**
   - `RingSynthEngine` and `cli.py` pass capture device configuration strictly through KSL-02's `CaptureConfig` / `validate_monitor_device` defaulting to `@DEFAULT_MONITOR@`. Microphone inputs are impossible to open.
2. **Zero Software Color-Bleed Mud (Ultra Kernel #3):**
   - `RingSynthEngine` delegates all layer evaluation and compositing strictly to `ZeroBleedCompositor`, sending post-gamma `led_colors` to OpenRGB SDK and pre-gamma `preview_colors` to the Web UI ring visualizer.
3. **Safe Hardware Boundary (Ultra Kernel #4):**
   - Hardware communication occurs solely via `OpenRGBClient` (`127.0.0.1:6742`, Direct mode). When offline or disconnected, the engine continues rendering live preview frames smoothly and reconnects automatically via `OpenRGBClient`'s exponential backoff.
4. **Localhost-Only Control Surface (Builder Invariant #3):**
   - Both `LocalWebServer` and `cli.py` validate bind hosts strictly against `{"127.0.0.1", "localhost", "::1"}`, rejecting `0.0.0.0`, `::`, and remote addresses before socket creation.
5. **Clean Concurrency & Zero Leaked Threads:**
   - All engine state mutations and snapshots synchronize via `RLock`; SDK I/O happens outside long-held UI locks or safely with bounded timeouts; WebSocket hub closes active client sockets before `ThreadingHTTPServer.shutdown()` so every background thread exits cleanly.

---

## 5. Planned Local Verification & Receipts

1. Refresh editable package install in `.venv`:
   ```bash
   cd /home/operator/Desktop/OpenRGBfanLED && .venv/bin/pip install --no-build-isolation --no-deps -e .
   ```
2. Run full fresh `pytest` suite across the entire repository:
   ```bash
   cd /home/operator/Desktop/OpenRGBfanLED && .venv/bin/python -m pytest -v
   ```
3. Run live localhost HTTP + REST + WebSocket smoke check on an ephemeral `127.0.0.1` port verifying `/`, `/api/v1/state`, and `/ws` telemetry delivery with clean shutdown.
4. Record complete file inventory, design notes, any local remaps (if needed), and fresh command outputs in `receipts/ksl04_stage2_build.md`.
