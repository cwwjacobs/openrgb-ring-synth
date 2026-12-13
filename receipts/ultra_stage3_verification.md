# Ultra Stage 3 — Whole-Build Infra Verification Receipt

- **KSL Scope:** Whole build (`KSL-01` → `KSL-02` ∥ `KSL-03` → `KSL-04`) under `UKSLMap.md`
- **Date:** 2026-12-13
- **Role:** Field Agent Auditor (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6
- **Governing Documents Read:** `UKSLMap.md`, `contracts/auditor_invariants.md`, `contracts/builder_invariants.md`, `Standards.md`
- **Target Machine:** Void Linux, Python 3.14.8, PipeWire 1.6.10, i5/AMD host (see `Standards.md` §5)
- **Verdict:** **PASS** — whole-build Infra verification satisfied, with three explicitly unverified external-boundary items (§9). No fabricated results; live hardware LED emission is **not** claimed.

---

## 1. Daily Contract Acceptance (2026-12-13)

I explicitly reaffirm acceptance of **`contracts/auditor_invariants.md`** in full for **2026-12-13**, together with the Ultra Kernel in `UKSLMap.md`, `contracts/builder_invariants.md`, `Standards.md`, and Terminus Protocol U-KSL Core Canon v0.6. I performed adherence review first, then fresh verification, executed every command below on this machine at the timestamps shown, made **zero edits** to production source, tests, presets, or configs, and report every boundary that remains unverified.

---

## 2. Traversal Adherence (First Gate)

| KSL | Receipt chain | Final local audit | Remap cycles |
| --- | --- | --- | --- |
| `KSL-01` | `ksl01_stage1_map.md` → `stage1_remap1` → `stage2_build` → `stage2_remap1_build` → `stage3_audit` → `stage3_remap1_audit` | **PASS** | 1 |
| `KSL-02` | `ksl02_stage1_map.md` → `remap1` → `remap2` → `stage2_build` → `stage2_remap2_build` → `stage3_audit` → `stage3_remap2_audit` | **PASS** | 2 |
| `KSL-03` | `ksl03_stage1_map.md` → `remap1` → `stage2_build` → `stage2_remap1_build` → `stage3_audit` → `stage3_remap1_audit` | **PASS** | 1 |
| `KSL-04` | `ksl04_stage1_map.md` → `remap1` → `remap2` → `remap3` → `stage2_build` → `stage2_remap3_build` → `stage3_audit` → `stage3_remap3_audit` | **PASS** | 3 |

- Every remap stayed inside the Ultra contract; no KSL required output, handoff, acceptance check, Ultra Kernel invariant, or KSL boundary was altered (`UKSLMap.md` §8 ladder honored).
- All Stage 1/2/3 receipts for the four KSLs are present in `receipts/` and were preserved across later remaps.
- Repository footprint: the only **tracked** modification is `pyproject.toml` (+6 lines: `[project.scripts]` entrypoint and package-data globs). All other build content is new untracked source/tests/presets/receipts, so no KSL-01..03 module was silently rewritten during KSL-04 work.

---

## 3. Fresh Repository Verification

### 3.1 Full `pytest` suite (`.venv`)

Command:
```bash
cd /home/operator/Desktop/OpenRGBfanLED && .venv/bin/python -m pytest -q
```
Fresh result (exit `0`, two consecutive runs):
```text
222 passed in 3.81s
222 passed in 3.85s
```
(`222 tests collected in 0.11s`; Python 3.14.8, pytest 9.2.0 — actual run, not a historical count.)

### 3.2 Frontend ES-module syntax

Command:
```bash
for js in src/openrgb_ring_synth/web/static/*.js src/openrgb_ring_synth/web/static/components/*.js; do node --check "$js"; done
```
Result: **all 9 modules OK** (`api.js`, `app.js`, and the 7 `components/*.js`).

### 3.3 Zero external runtime dependencies

- `pyproject.toml` → `dependencies = []`.
- `.venv/bin/pip list`: `openrgb-ring-synth 0.1.0 (editable)`, `pytest 9.2.0` + pytest deps, `pip` only.
- Fresh AST audit across all **29** Python modules under `src/openrgb_ring_synth/`: `non-stdlib imports: NONE`.

### 3.4 Contract/schema checks carried forward

`ksl04_stage3_remap3_audit.md` already recorded strict `_sdk_lock -> _lock` ordering (0 inversions), exact `Preset`/`LayerSpec` schema-key alignment, and 0 leaked threads under a 3-thread storm. Those checks were re-exercised in this run by the live challenge battery (§6) and clean teardown (§8).

---

## 4. Live Integrated Runtime — Launch

Command (real PipeWire monitor, SDK left enabled so offline degradation is exercised):
```bash
cd /home/operator/Desktop/OpenRGBfanLED && .venv/bin/python -m openrgb_ring_synth --port 8799 --telemetry-hz 30
```
Startup output:
```text
openrgb-ring-synth listening on http://127.0.0.1:8799 (ws: ws://127.0.0.1:8799/ws, preset: ice-comet-bass-flash, audio: @DEFAULT_MONITOR@, sdk: 127.0.0.1:6742)
```
Listener confirmed localhost-only:
```text
LISTEN 0 5 127.0.0.1:8799 0.0.0.0:*
```

Static + REST endpoints served live:

| Path | Status | Content-Type | Bytes |
| --- | --- | --- | --- |
| `/` | 200 | `text/html; charset=utf-8` | 2778 |
| `/styles.css` | 200 | `text/css; charset=utf-8` | 15714 |
| `/tokens.css` | 200 | `text/css; charset=utf-8` | 4666 |
| `/app.js` | 200 | `application/javascript; charset=utf-8` | 8800 |
| `/api/v1/state` | 200 | `application/json; charset=utf-8` | 13078 |
| `/api/v1/presets` | 200 | `application/json; charset=utf-8` | 913 |

Engine state under an **offline OpenRGB SDK Server**: `running=true`, `mode=live`, `audio.state=running`, `audio.reconnect_count=0`, `sdk.state=offline`, `sdk.last_error="[Errno 111] Connection refused"`, `fps_measured=60.0`. Live preview frames continue to render in preview mode with `sdk_frames_pushed=0` — graceful degradation confirmed, no crash, no fake push.

### 4.1 Zero Audio Hijacking — PipeWire-level proof

`wpctl status` while the engine was live showed the capture client bound only to a **sink monitor**:
```text
70. openrgb-ring-synth
    73. input_FR  < ALC897 Digital:monitor_FR  [active]
    75. input_FL  < ALC897 Digital:monitor_FL  [active]
```
No microphone source (`alsa_input.*`, `bluez_input.*`) was opened at any point. After shutdown, the stream disappeared from `wpctl status` — no lingering capture client.

### 4.2 Live DSP proof (real audio, real sink)

Injected a 3 s, 50 Hz pulsed bass tone with `pw-play` while streamed telemetry was recorded over the WebSocket (136 frames in 4.5 s at 30 Hz):
```text
band sub_bass : max=1.0000 mean=0.1904
band kick     : max=0.0601 mean=0.0086
band mids     : max=0.0010 mean=0.0001
band highs    : max=0.0000 mean=0.0000
```
A 50 Hz tone landing almost entirely in `sub_bass` with flat mids/highs proves real FFT band separation and onset tracking on live PipeWire monitor audio, not synthetic replay.

---

## 5. WebSocket Telemetry Contract

Telemetry frames observed live (`type=telemetry`, 136/136 well-formed):
- Top-level keys: `audio`, `bands`, `blackout`, `fps_measured`, `fps_target`, `gamma`, `mapper`, `master_brightness`, `mode`, `preset_id`, `preview_colors`, `sdk`, `timestamp`, `type`, `winning_layers`.
- `audio` block reports `device=@DEFAULT_MONITOR@`, `frames_processed`, `reconnect_count`, `last_error`, `source_connected`, `rms`, `peak`, `sequence`.
- `bands` carries per-band `level`, `raw_energy`, `baseline`, `flux`, `onset`, `onset_strength`, `hit_recent`.
- `preview_colors` and `winning_layers` expose exactly the 24-LED topology (dual-loop Halo², 2 ring zones), enabling UI decoupling per `UKSLMap.md` §6.

---

## 6. Challenge Battery (adversarial, live server)

| # | Challenge | Result | Evidence |
| --- | --- | --- | --- |
| C1 | Rapid preset switching, 60 switches across all 3 presets | **PASS** | 0 errors in 0.31 s (192.8 switches/s); engine still `live` and rendering afterwards |
| C2 | Zero-bleed, `ice-comet-bass-flash` (blue-ice + neon-green), 60 live frames × 24 LEDs | **PASS** | Every non-black pixel within ±30° of the blue-ice or neon-green hue; **no purple/pink/cyan intermediates** |
| C3 | Zero-bleed, `ring-split-halo` (blue hub + crimson halo + ice-white sparkle), 60 frames | **PASS** | Only blue / crimson / white hue families; clean |
| C4 | Single-LED mapper probe while SDK offline | **PASS** | `mode=single`, `highlighted_indices=[3]`, probe color `#FFFFFF` on `#000000`, `sdk_pushed=false`, engine reports `mode=mapper` |
| C5 | Range probe + clear | **PASS** | `[10,11,12,13,14]` then `[]` |
| C6 | Mapper exit restores render loop | **PASS** | `mode=live`, frames continue |
| C7 | Blackout on/off while SDK offline | **PASS** | `PATCH /api/v1/engine` → `blackout=true` then `false`; no exceptions |
| C8 | Missing preset error hygiene | **PASS** | `404 {"error": "Preset 'does-not-exist' not found", "code": "not_found"}` |
| C9 | Offline SDK resilience across all control operations | **PASS** | `sdk.state=offline`, engine alive, telemetry continuous |

---

## 7. Real Browser Rendering (closes KSL-04 unverified item #3)

Headless Chrome (`google-chrome --headless=new`, `--virtual-time-budget=8000`, 1600×1000) against the live server:

- **Idle:** `MODE: LIVE`, `AUDIO: IDLE`, `SDK: OFFLINE`, `FPS: 60/60`, `WS: LIVE`; 3-layer stack rendered with locked colors `#38A6FF`, `#FF1E3C`, `#E6F7FF`; 24-LED ring visualizer; `receipts/evidence/ultra_stage3_ui_idle.png`.
- **With live bass playing:** `AUDIO: ACTIVE`, `RMS 0.36`, `Sub-Bass 66% HIT`, `Kick 3%`; ring visualizer shows the crimson outer halo flash while the blue inner hub base stays lit; `receipts/evidence/ultra_stage3_ui_live_bass.png`.
- DOM inspection confirmed all panels populated from live telemetry (preset bar, band tuning sliders, layer editor, mapper panel), i.e. REST + WS → UI wiring works in a real browser, not only `node --check`.
- Only Chrome stderr noise: benign `/etc/machine-id contains 0 characters` policy warning; no page errors, no refused connections.

---

## 8. Clean Shutdown & Leak Check

After `SIGTERM` to the runner:
```text
8799 closed
wpctl Streams: (empty — no openrgb-ring-synth client, no parec)
no engine processes
```
No orphaned capture subshell, no leaked PipeWire stream, no zombie process.

---

## 9. Explicitly Unverified Items (Honest Reporting)

1. **Live physical LED emission over OpenRGB SDK Server** (`127.0.0.1:6742` still offline, `[Errno 111] Connection refused`). End-to-end TCP/SDK framing is covered by the mocked-server tests in the 222-test suite, but actual light output on the `ASUS PRIME B550M-A WIFI II` + Cooler Master MF120 Halo² fans is **unverified**. The real hub/halo LED index order must still be discovered with the interactive mapper once OpenRGB's SDK Server is running.
2. **Live Bluetooth A2DP preservation.** No Bluetooth audio device was connected during this run (`pactl`: no bluez card), so `a2dp-sink-sbc_xq` preservation could not be observed live. The host configuration (`bluetooth.autoswitch-to-headset-profile=false`) and the code-level monitor-only guard were verified; live BT coexistence remains **unverified**.
3. **Physical pointer interaction and long-duration soak.** The browser was exercised headlessly (render + live telemetry). Real mouse/keyboard interaction on the mapper/theme panels and a multi-hour soak were not run here.

---

## 10. Non-Blocking Observations (not failing signals)

- `fps_measured` can transiently read above `fps_target` immediately after bursty control operations (e.g. 192 / 429 after rapid switching) because each control call `set()`s the wake event and the 30-frame measurement window then contains several near-simultaneous frames. In steady state the UI shows `FPS: 60/60`. This does not violate any `UKSLMap.md` required output or acceptance check. Routed as a future hardening note (e.g. minimum-window or EMA smoothing for the displayed FPS), **not** a defect signal requiring a remap.

---

## 11. Final Verdict

**PASS** — Ultra Stage 3 whole-build Infra verification.

- Fresh verification: `222 passed`, 0 external runtime dependencies, 9/9 ES modules valid.
- Live infra: localhost-only server, real PipeWire sink-monitor capture with PipeWire-level proof of no microphone use, live 30 Hz telemetry, real bass DSP response.
- Adversarial: rapid switching, zero-bleed hue invariants, mapper probes, blackout, offline SDK degradation, and 404 hygiene all passed.
- Real browser render verified with screenshots in `receipts/evidence/`.
- Unverified boundaries are stated in §9 and are external-hardware/live-device items only — none is claimed as passing.

**Run complete.** Remaining real-world sign-off (live hardware LED smoke test, live Bluetooth A2DP check) belongs to the Responsible Operator once OpenRGB's SDK Server is running.
