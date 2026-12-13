# U-KSL Ultra Stage 1 Map — openrgb-ring-synth

**Methodology:** Terminus Protocol — U-KSL Core Canon v0.6 (`https://terminusprotocol.io/uksl-core-canon.md`)
**Repository Root:** `/home/operator/Desktop/OpenRGBfanLED/`
**Remote:** `https://github.com/cwwjacobs/openrgb-ring-synth`
**Status:** Ultra Stage 1 Map (Pending Repo Init & Traversal Kickoff)

---

## 1. Roles & Governance

- **Responsible Operator:** Corey — holds authority and final accountability for the Goal, Kernel, Ultra Map approval, Ultra-level amendments and reframes, and real-world sign-off on what ships.
- **CoCreator / Head of Field Agents & Implementation (Orchestrator):** Gem — equal partner in technical agency; fills technical/domain gaps, surfaces terminology or architectural conflicts before they alter trajectory, reports knowledge gaps and mistakes honestly, orchestrates Intra KSLs, and runs Ultra Stage 3.
- **Field Agents (Builder / Auditor Subagents):** Execute individual Intra KSLs strictly inside this approved Ultra Map after explicitly accepting the governing daily contract in `contracts/`.

**Daily Contract Requirement:**
`contracts/builder_invariants.md` and `contracts/auditor_invariants.md` are authoritative day by day. At the start of any new day, any agent that has not explicitly accepted its applicable invariants contract must escalate to its orchestrator (CoCreator), or directly to the Responsible Operator if not under an orchestrator's supervision, before acting.

---

## 2. Ultra Goal & Kernel Relationships

### Ultra Goal (What Must Become True)
Build a clean, modular, ring-aware, audio-reactive RGB engine for the `ASUS PRIME B550M-A WIFI II` + Cooler Master Halo² / case intake fan setup over OpenRGB's SDK Server — delivering full-spectrum 48 kHz PipeWire audio analysis, crisp bass-onset flashes, modular mix-and-match layers (including circular `AudioComet`), zero muddy software color bleed, an interactive LED ring mapper, and a standardized, customizable localhost Web UI with saved presets.

### Ultra Kernel (What Must Remain True)
1. **Quality, Cleanliness & Modularity:** Builders must never sacrifice quality. Code, DSP/compositor systems, and user interfaces must be clean, standardized, customizable, and modular wherever possible.
2. **Zero Audio Hijacking:** Read-only capture from PipeWire's active output sink monitor (`@DEFAULT_MONITOR@`). Never open a microphone source, never trigger Bluetooth HFP/headset profile switching, and automatically follow output sink changes and reconnects.
3. **Zero Software Color-Bleed Mud:** Discrete locked hex colors per layer. Default compositing uses `hard-replace` or `fade-through-black` (never `QLinearGradient` + `Screen` blend soup). Apply gamma correction and per-layer brightness caps so high-luminance green never washes out red or blue.
4. **Safe Hardware Boundary:** Communicate with hardware exclusively through OpenRGB's SDK Server (`127.0.0.1:6742`) in `Direct` mode. Never touch raw USB HID or I2C registers directly. Degrade gracefully when the SDK Server is offline.
5. **Ring-Aware Geometry:** Model circular fan rings (`inner_ring`, `outer_ring`, per-fan zones) with true wrap-around indexing rather than treating fans as a smeared 120-LED straight line.
6. **Governance & Verification Integrity:** Daily contracts in `contracts/` are respected without exception; mistakes are reported neutrally; dishonesty, fabrication, or fake PASS results are P0; local `.venv` + fresh `python -m pytest` verification is required.

---

## 3. Scope Boundaries

- **In-Scope:**
  - Repo governance files (`UKSLMap.md`, `contracts/`, `Standards.md`, `AGENTS.md`, `CLAUDE.md`, `pyproject.toml`, `.gitignore`).
  - Shared typed schemas (`Topology`, `RingZone`, `AudioFrame`, `Preset`, `LayerConfig`).
  - OpenRGB SDK TCP client (`127.0.0.1:6742`, Direct mode, reconnect, LED mapper probe helpers) + mocked SDK test harness.
  - PipeWire 48 kHz float32 sink-monitor audio reader + configurable multi-band FFT & onset detector.
  - Modular pluggable layer engine (`Solid`, `AudioComet`, `BandFlash`, `Sparkle`) + zero-bleed compositor + starter presets & JSON persistence.
  - Integrated real-time frame loop, interactive LED ring mapper, standardized/customizable localhost Web UI (`127.0.0.1`), and CLI launcher.
  - Comprehensive offline `pytest` suite + live PipeWire/UI sanity checks (+ live OpenRGB SDK smoke test when SDK Server is running).
- **Out-of-Scope:**
  - Modifying OpenRGB's C++ source code or `libOpenRGBEffectsPlugin.so`.
  - Raw USB HID / SMBus / I2C motherboard access.
  - Altering host WirePlumber configuration (already configured).
  - Non-localhost networking, multi-user authentication, or cloud services.

---

## 4. Bounded Intra KSL Set, Order & Authorized Overlap

| KSL | Title | Depends On | Authorized Overlap |
| --- | --- | --- | --- |
| **KSL-01** *(First)* | Core Infra, Contracts, Topology & OpenRGB SDK Transport | None | Sequential (establishes shared contracts) |
| **KSL-02** | PipeWire 48 kHz Monitor Audio & Multi-Band Onset Engine | KSL-01 | May overlap with KSL-03 |
| **KSL-03** | Modular Layer Engine, `AudioComet` & Zero-Bleed Compositor | KSL-01 | May overlap with KSL-02 |
| **KSL-04** | Integrated Engine Loop, Interactive LED Mapper & Local Web UI | KSL-01, KSL-02, KSL-03 | Final integration KSL |

---

## 5. Per-KSL Required Outputs & Acceptance Checks (Fixed Contract)

### KSL-01 — Core Infra, Shared Contracts, Topology & OpenRGB SDK Transport
- **Required Outputs:**
  - Local `.venv` setup with `pytest` installed and editable package install (`pyproject.toml`).
  - Shared typed data contracts (`Topology`, `RingZone`, `AudioFrame`, `BandSignal`, `LayerSpec`, `Preset`) and JSON topology persistence.
  - OpenRGB SDK TCP client supporting protocol framing, Direct mode selection, LED buffer updates, graceful offline/reconnect handling, and single-LED / range highlight helpers for mapping.
  - Mocked OpenRGB SDK server test harness.
- **Acceptance Checks:**
  - Fresh `python -m pytest` passes protocol framing, circular ring wrap-around math, topology JSON round-trip, and SDK offline/reconnect behavior.
  - Stage 3 adherence check passes against KSL-01 Stage 1 map, `contracts/builder_invariants.md`, and `Standards.md`.

### KSL-02 — PipeWire 48 kHz Monitor Audio & Multi-Band Onset Engine
- **Required Outputs:**
  - Read-only PipeWire monitor audio capture module (48 kHz float32, `@DEFAULT_MONITOR@`, auto-recovery on sink change/disconnect, never opens a microphone source).
  - Configurable multi-band FFT & transient onset detector (`sub_bass`, `kick`, `mids`, `highs` covering 20 Hz–16+ kHz) producing `AudioFrame` with normalized levels and sharp onset triggers.
- **Acceptance Checks:**
  - Fresh `python -m pytest` passes synthetic DSP tests: sub-bass impulse onset detection, >5 kHz hi-hat/high-frequency detection, baseline adaptation, and silence/disconnect recovery.
  - Live PipeWire monitor smoke check confirms audio capture works without opening any mic source or shifting Bluetooth profile off A2DP (when Bluetooth headset is connected).
  - Stage 3 adherence check passes.

### KSL-03 — Modular Layer Engine, `AudioComet` & Zero-Bleed Compositor
- **Required Outputs:**
  - Pluggable layer registry + clean modular implementations: `Solid`, `AudioComet` (circular wrap-around orbit with configurable bass spawn, speed kick, tail punch, direction flip), `BandFlash` (1-frame sharp attack, configurable decay), and `Sparkle`.
  - Zero-bleed compositor supporting `replace` and `fade_black` blend modes, gamma correction, and per-layer brightness caps.
  - Starter presets (*Ice Comet + Bass Flash*, *Dual Counter-Comet*, *Ring Split*) and preset JSON load/save manager.
- **Acceptance Checks:**
  - Fresh `python -m pytest` proves:
    - Zero cross-hue bleed invariant (blue-ice + neon-green and red + green never mix into washed purple/pink intermediate colors under `replace`/`fade_black`).
    - Seamless circular wrap-around indexing across ring boundaries.
    - 1-frame onset-to-flash attack snap and monotonic decay.
    - Preset JSON round-trip and modular layer registration.
  - Stage 3 adherence check passes.

### KSL-04 — Integrated Engine Loop, Interactive LED Mapper & Local Web UI
- **Required Outputs:**
  - Real-time engine loop connecting PipeWire audio → compositor → OpenRGB SDK (gracefully running in preview/offline mode if OpenRGB SDK Server is not listening).
  - Interactive LED Ring Mapper mode (highlight single LED / step / range to discover exact hub/fan/ring indices and save topology).
  - Standardized, customizable, modular localhost Web UI (`127.0.0.1`) featuring live band meters, interactive ring preview, layer stack editor (color pickers, brightness caps, band routing, blend mode), LED mapper panel, theme/customization tokens, and preset management.
  - Clean CLI launcher entrypoint.
- **Acceptance Checks:**
  - Fresh `python -m pytest` passes HTTP/WebSocket API tests, mapper mode tests, live preset/layer mutation tests, and headless end-to-end pipeline tests.
  - Localhost server boots cleanly, serves the Web UI, and streams live telemetry.
  - Stage 3 adherence check passes.

---

## 6. Handoffs & Infra Composition

- KSL-01 fixes the shared Python contracts (`src/openrgb_ring_synth/models.py` or equivalent mapped in KSL-01 Stage 1) consumed by KSL-02, KSL-03, and KSL-04.
- Every module must be independently importable and unit-testable without requiring live hardware or a running OpenRGB GUI.
- UI consumes strictly documented JSON/WebSocket schemas from the engine layer so UI and engine remain cleanly decoupled.

---

## 7. Receipt Classes & Ultra Stage 3 Target

### Required Receipts (stored in `receipts/`)
- Per-KSL Stage 1 local map.
- Per-KSL Stage 2 build summary & file inventory.
- Per-KSL Stage 3 adherence report + fresh `python -m pytest` command & output.
- Any local-remap receipts (stating what failed, what changed, and why the fix stayed inside this Ultra Map).
- Ultra Stage 3 whole-build sanity check report.

### Ultra Stage 3 — Final Infra Sanity Check Target
- Verify traversal adherence to this Ultra Map and all contracts in `contracts/`.
- Run full fresh `python -m pytest` across the entire repository in `.venv`.
- Launch the integrated engine + Web UI against live PipeWire sink monitor and verify:
  - Bluetooth audio profile remains A2DP (zero mic hijacking).
  - Web UI loads and streams live telemetry cleanly on `127.0.0.1`.
  - Challenge tests pass (rapid preset switching, red/green/blue zero-bleed invariant, offline OpenRGB resilience).
- If OpenRGB SDK Server (`127.0.0.1:6742`) is running, execute a live hardware smoke test; if it is offline, explicitly record live hardware LED output as **unverified** (never fake a PASS).

---

## 8. Signal Routing, Amendment Ownership, Failure Ladder & Exit Bounds

- **Local Defects / Build Deviations:** Retry failed step once unchanged (unless cause is already known to be in the map). Second failure returns to the owning KSL's Stage 1 for an unattended mapped fix + receipt.
- **Ultra Escalation:** Any fix that fails twice at KSL scope, or any change affecting required outputs, handoffs, acceptance checks, the Ultra Kernel, or the Intra KSL set, returns to **Ultra Stage 1** for Responsible Operator approval.
- **Reframe:** A remapped Ultra that fails twice stops and returns to the Responsible Operator as a Reframe.
- **Exit:** Ultra Stage 3 PASS completes the run; the CoCreator (Orchestrator) reports to the Responsible Operator with all receipts and an explicit list of anything remaining unverified.
