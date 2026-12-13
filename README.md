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
