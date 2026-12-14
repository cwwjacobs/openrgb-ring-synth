# openrgb-ring-synth

Modular, ring-aware, audio-reactive RGB synth engine built for OpenRGB's SDK Server (`127.0.0.1:6742`) and 48 kHz PipeWire output-monitor audio capture.

Repository: `https://github.com/cwwjacobs/openrgb-ring-synth`

## Governance & Build Method

This repository is built under **Terminus Protocol — U-KSL Core Canon v0.6**:

- `UKSLMap.md` — Top-level Ultra Stage 1 Map and KSL contract.
- `contracts/builder_invariants.md` — Authoritative daily invariants for Stage 2 / Builders.
- `contracts/auditor_invariants.md` — Authoritative daily invariants for Stage 3 / Auditors.
- `Standards.md` — Modular engineering, DSP, compositor, UI standards, and hardware caveats.
- `receipts/` — Per-KSL and Ultra Stage 3 verification receipts.

## Structure

- `contracts/` — Unchanging Builder & Auditor invariant contracts.
- `src/openrgb_ring_synth/` — Modular engine packages (`audio/`, `compositor/`, `sdk/`, `topology/`, `web/`).
- `presets/` — Starter and saved JSON presets.
- `tests/` — Offline unit, DSP, compositor, and integration tests (`python -m pytest`).
- `receipts/` — Stage 1/2/3 build and audit receipts.
- `receipts/evidence/` — Live screenshots captured during Ultra Stage 3 verification.

## One-Click Launchers

- `scripts/launch.sh` — starts the OpenRGB SDK server on `127.0.0.1:6742` (if not already running), starts the engine + Web UI on `127.0.0.1:8765`, then opens the UI. Safe to run when things are already up; logs go to `~/.local/state/openrgb-ring-synth/`.
- `scripts/stop.sh` — stops the engine and the OpenRGB SDK server. It only signals Python/OpenRGB processes, never shells that merely mention the script names.
- Desktop and Applications-menu entries (installed locally): **OpenRGB Ring Synth** and **Stop OpenRGB Ring Synth**.

OpenRGB must run outside any agent sandbox — sandboxes get a synthetic `/dev` without `hidraw*` nodes, so OpenRGB would see zero controllers.

## Status

- **Ultra Stage 3 whole-build verification: PASS (2026-12-13)** — see `receipts/ultra_stage3_verification.md`.
- KSL-01 → KSL-04 complete, with fresh `.venv` suite (`222 passed`), live PipeWire sink-monitor capture (no microphone source opened), live WebSocket telemetry, rapid-preset-switch and zero-bleed challenge batteries, and real headless-browser rendering verified.
- Unverified external boundaries: physical LED output through OpenRGB's SDK Server (`127.0.0.1:6742`) and live Bluetooth A2DP coexistence (no Bluetooth audio device was connected). Both are recorded honestly in the Ultra Stage 3 receipt — never faked as PASS.
