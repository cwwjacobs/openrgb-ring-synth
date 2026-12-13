# Standards, Conventions & Documented Caveats (`Standards.md`)

This file is the living companion to `contracts/builder_invariants.md` and `contracts/auditor_invariants.md`.
- **`contracts/`** holds unbreakable, unchanging invariants.
- **`Standards.md`** holds evolving design standards, module/UI conventions, hardware/platform caveats, and explicitly documented exceptions.

Any deliberate exception to a standard below (never to a hard invariant in `contracts/`) must be recorded in **Section 6 (Documented Exceptions)** with date, owning KSL, rationale, and receipt reference.

---

## 1. Python & Repository Architecture Standards
- **Layout:** Standard `src/` package layout under `src/openrgb_ring_synth/`:
  - `models.py` — Shared typed dataclasses/protocols (`Topology`, `RingZone`, `AudioFrame`, `BandSignal`, `LayerSpec`, `Preset`, `RgbColor`).
  - `sdk/` — OpenRGB SDK TCP transport, protocol framing, reconnect logic, and LED probe helpers.
  - `topology/` — Fan/ring topology loader, circular wrap-around indexing, JSON persistence.
  - `audio/` — PipeWire monitor capture, FFT windowing, multi-band energy & onset detector.
  - `compositor/` — Pluggable layer registry, individual layer modules (`Solid`, `AudioComet`, `BandFlash`, `Sparkle`), zero-bleed compositor, gamma & brightness cap pipeline, preset store.
  - `web/` — Localhost HTTP/WebSocket server, REST/WS schema handlers, modular static frontend assets.
  - `engine.py` / `cli.py` — Integrated runtime loop and CLI entrypoint.
- **Modularity & Typing:**
  - Use explicit type annotations and `dataclasses` / `Protocol` interfaces at module boundaries.
  - Keep every subsystem independently importable and testable without live PipeWire or live OpenRGB.
  - Register effect layers through a clean plugin/registry pattern so new layers can be added without modifying the compositor core.
- **Environment & Dependencies:**
  - Keep external runtime dependencies minimal and well-justified; install strictly inside `.venv/`.
  - Testing uses `python -m pytest` with `[project.optional-dependencies] test = ["pytest"]`.

---

## 2. Audio & DSP Standards
- **Capture format:** 48,000 Hz, `float32le`, mono-mixed or stereo from PipeWire's default output sink monitor (`@DEFAULT_MONITOR@`).
- **Spectrum & Bands:** Hann-windowed real FFT with configurable frequency bands (defaulting to Sub-Bass `20–75 Hz`, Kick `75–180 Hz`, Mids `250–2500 Hz`, Highs `5000–16000 Hz`).
- **Onset Detection:** Rolling-baseline spectral flux / energy delta with configurable threshold and cooldown so bass hits fire crisp 1-frame triggers rather than sluggish volume swells.
- **Resilience:** Zero-crash recovery on silence, sink switching, or Bluetooth disconnect/reconnect.

---

## 3. Color, Compositing & Ring Geometry Standards
- **Locked Discrete Colors:** Represent layer colors as explicit hex (`#RRGGBB`) / `(r, g, b)` tuples; never generate unintended cross-color linear gradients between separate layers or bands.
- **Zero-Bleed Compositing:**
  - Default layer blend modes: `replace` (hard override when active above threshold) and `fade_black` (brightness fades toward `#000000` before handoff).
  - Never default to `Screen` or additive multi-hue mixing that pushes red+green+blue toward washed-out pastel purple/pink.
- **Perceptual & Gamma Balance:**
  - Support gamma correction (default ~`2.2`, customizable) so low-level tails stay clean without false-bright color tint.
  - Support per-layer brightness caps (0.0–1.0) so perceptually bright green LEDs can be balanced against deep blue and red.
- **Circular Rings:** Every `RingZone` defines an ordered list of LED indices and `is_ring: bool`; ring math wraps seamlessly modulo ring length (`idx % len(ring)`).

---

## 4. Standardized, Customizable & Modular UI Standards
- **Localhost Only:** Bind strictly to `127.0.0.1` (configurable port, default e.g. `8765`).
- **Theme Tokens & Customization:** Style the Web UI via semantic CSS custom properties (`--bg-*`, `--surface-*`, `--accent-*`, `--text-*`, `--radius-*`, `--space-*`) so themes/layouts can be customized cleanly in one place.
- **Modular Frontend Components:** Organize UI panels as clean, decoupled modules:
  1. **Status Bar** (PipeWire capture state, OpenRGB SDK connection state, FPS, master brightness, quick blackout).
  2. **Live Band Meters** (real-time sub-bass / kick / mids / highs levels + onset flash indicators + adjustable Hz/threshold sliders).
  3. **Ring Preview & LED Mapper** (visual fan ring preview + interactive single-LED / range probe to discover and save real hardware ring indices).
  4. **Layer Stack Editor** (add/remove/reorder/mute layers, pick layer type, assign ring/zone, pick locked hex color, cap brightness, bind band trigger/modulation, choose blend mode).
  5. **Preset Manager** (instant switch, save, duplicate, delete, JSON import/export).
- **Schema Discipline:** UI communicates strictly over versioned JSON REST endpoints + a lightweight telemetry WebSocket.

---

## 5. Hardware & Platform Outliers / Caveats (Target Machine)
1. **Motherboard Controller:** `ASUS PRIME B550M-A WIFI II` (`ASUS Aura USB Mainboard Device`, firmware `AULA3-AR42-0222`, USB `0b05:1939`).
   - Exposes `Aura Mainboard` (2× 12V 4-pin non-addressable headers) and `Addressable RGB Header 1` (single addressable channel configured up to 500 LEDs, currently set to 120 in OpenRGB).
   - Writes Direct-mode LEDs in ~20-LED USB HID chunks — trimming zone LED count to the real physical maximum reduces packet count and latency.
2. **Physical Fan Topology:**
   - **5-port SATA-powered Cooler Master ARGB hub:** 2 front case intake fans (top + middle; bottom intake unlit), 1 top exhaust Cooler Master MF120 Halo², 2 CPU cooler Cooler Master MF120 Halo² (push + pull).
   - **Board 3-pin ARGB header near rear:** 1 rear Cooler Master MF120 Halo².
   - Each MF120 Halo² has 24 Dual-Loop ARGB LEDs (inner hub + outer halo ring). Exact parallel vs. sequential index mapping is verified interactively via the LED Ring Mapper once live SDK is enabled.
3. **Optical & Perceptual Caveats:**
   - Halo² frosted rings and translucent white blades physically diffuse light between adjacent LEDs on the same fan. Keeping contrasting hues separated by ring/zone or timed flash—and capping green brightness—prevents optical washout.
   - SATA hub power eliminates 5V motherboard-header voltage sag on hub fans during bright flashes.
4. **Host OS & Audio Stack (Void Linux):**
   - Void Linux (runit; no `systemd` / `journalctl`). Benign `mod.rt` RTKit warnings from `wpctl` are expected and non-fatal.
   - PipeWire `1.6.x` + WirePlumber `0.5.x` with `bluetooth.autoswitch-to-headset-profile=false` persisted on host (`soundcore Q20i` Bluetooth headset runs `a2dp-sink-sbc_xq`).
5. **OpenRGB SDK Server Prerequisite:**
   - Live LED updates require OpenRGB running with **SDK Server** enabled on `127.0.0.1:6742`. When offline, the engine and Web UI remain fully usable in simulation/preview mode, and live hardware checks are explicitly marked unverified.

---

## 6. Documented Exceptions

| Date | KSL | Standard Touched | Rationale | Receipt |
| --- | --- | --- | --- | --- |
| *(none yet)* | — | — | — | — |
