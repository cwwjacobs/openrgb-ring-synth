# KSL-01 Stage 1 — Local Map

- **KSL ID:** `KSL-01` — Core Infra, Shared Contracts, Topology & OpenRGB SDK Transport
- **Date:** 2026-12-13
- **Role:** Field Agent Builder (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6
- **Governing Documents Read:** `UKSLMap.md`, `contracts/builder_invariants.md`, `Standards.md`

---

## 1. Daily Contract Acceptance (2026-12-13)

I explicitly accept **`contracts/builder_invariants.md`** in full for **2026-12-13**, together with the Ultra Kernel in `UKSLMap.md`, `Standards.md`, and Terminus Protocol U-KSL Core Canon v0.6. I will build strictly within this Stage 1 map, preserve quality/modularity/standardization, never bypass `.venv` or weaken checks, report any mistakes or limits honestly, and return to Stage 1 with a remap receipt if any planned step requires a changed approach.

---

## 2. Local Scope & Exclusions (Inside Ultra Map Contract)

### In-Scope for KSL-01
1. **Local Python Environment (`.venv`):**
   - Create `/home/operator/Desktop/OpenRGBfanLED/.venv` using host `python3` (Python 3.14.8).
   - Install the package in editable mode with test extras: `pip install -e '.[test]'` (strictly inside `.venv`, never globally or with `--break-system-packages`).
   - Run a non-mutating wheel availability probe (`pip install --dry-run --only-binary=:all: numpy`) to record honestly for KSL-02 whether a prebuilt `numpy` wheel exists for Python 3.14 on Linux x86_64. Keep `pyproject.toml` runtime `dependencies = []` (zero external runtime dependencies for KSL-01).
2. **Shared Typed Contracts (`src/openrgb_ring_synth/models.py` & `__init__.py`):**
   - Strongly typed, validated, immutable (`frozen=True` dataclasses) shared contracts consumed by KSL-02, KSL-03, and KSL-04:
     - `BlendMode` (`replace`, `fade_black` — enforcing Ultra Kernel #3 zero-bleed defaults and rejecting muddy modes such as `screen`)
     - `RgbColor` (`#RRGGBB` hex parse/format, strict validation, `clamped()`, `scaled()`, `with_gamma()`, OpenRGB 4-byte encode/decode, `to_dict()` / `from_dict()`)
     - `RingZone` (`id`, `name`, ordered `led_indices`, `is_ring`, `reverse`, `start_offset`, `group`)
     - `Topology` (`controller_name`, `zone_index`, `total_leds`, `rings`, `name`, `description`, `schema_version`)
     - `BandConfig`, `default_band_configs()` (defaulting to Sub-Bass 20–75 Hz, Kick 75–180 Hz, Mids 250–2500 Hz, Highs 5000–16000 Hz per `Standards.md`)
     - `BandSignal`, `AudioFrame` (including `band()` fallback and `silent()` factory)
     - `LayerSpec` (locked `color`, optional `secondary_color`, `brightness_cap`, `blend_mode` defaulting to `BlendMode.REPLACE`, `band_id`, `zone_id`, extensible `params`)
     - `Preset` (`id`, `name`, `description`, `gamma`, `master_brightness`, `fps`, `bands`, `layers`, `schema_version`)
   - Clean `to_dict()` / `from_dict()` JSON serialization and strict validation on all contract dataclasses.
3. **Ring-Aware Topology Subsystem (`src/openrgb_ring_synth/topology/`):**
   - `geometry.py`: circular wrap-around indexing (`logical_order`, `resolve_index`, `led_at_angle`, `led_angle`, `angular_distance`, `signed_circular_delta`, `ring_positions`), linear (`is_ring=False`) non-wrapping handling, and zone resolution (`resolve_zone_rings`, `resolve_zone_leds` supporting exact `ring.id`, virtual `"all"`, and `"group:<group>"`).
   - `store.py`: Cooler Master MF120 Halo²-friendly starter topology (`create_default_halo2_topology`: 24-LED dual-loop `inner_ring` `[0..7]` + `outer_ring` `[8..23]`, configurable `total_leds` up to 120+, plus `create_multi_halo2_topology`), atomic JSON persistence (`save_topology` via temp file + `fsync` + `os.replace`, `load_topology`, `load_or_create_topology`).
4. **OpenRGB SDK Binary TCP Transport & Mock Server (`src/openrgb_ring_synth/sdk/`):**
   - `protocol.py`: Pure OpenRGB SDK binary wire protocol (`ORGB` magic, `<4sIII` 16-byte header, packet IDs `0, 1, 40, 50, 100, 1000, 1050, 1051, 1052, 1100, 1101, 1102`, protocol versions `0..4`, full `ControllerData` / `ModeData` / `ZoneData` / `SegmentData` / `MatrixMap` / `LedData` encode/decode, `UpdateMode` / `UpdateLEDs` / `UpdateZoneLEDs` / `UpdateSingleLED` / `ResizeZone` codecs).
   - `client.py`: Thread-safe `OpenRGBClient` connecting to `127.0.0.1:6742` (`TCP_NODELAY`, loopback-only guard by default), protocol version negotiation (up to v4 with graceful v0 fallback), client name registration, controller enumeration & lookup, Direct mode selection (`UPDATEMODE` for `"Direct"`, `SETCUSTOMMODE` fallback), zone/controller/single LED updates, `push_zone_frame` (auto-Direct once per connection), unsolicited `DEVICE_LIST_UPDATED` draining, exponential reconnect backoff with injectable clock, graceful offline degradation, and LED mapper probe helpers (`highlight_single_led`, `highlight_range`, `highlight_indices`, `blackout`).
   - `mock_server.py`: Reusable localhost (`127.0.0.1`) threaded TCP `MockOpenRGBServer` supporting real-socket tests across protocol versions `0..4`, realistic default `ASUS PRIME B550M-A WIFI II` controller factory, live state inspection, unsolicited event push, and client-drop fault injection for KSL-01 and KSL-04 tests.
5. **Deterministic Offline Test Suite (`tests/`):**
   - `tests/test_models.py`, `tests/test_topology.py`, `tests/test_sdk_protocol.py`, `tests/test_sdk_client.py`.

### Explicit Exclusions (Not Built in KSL-01)
- PipeWire audio capture and FFT/onset DSP (`src/openrgb_ring_synth/audio/` — KSL-02).
- Effect layers, compositor pipeline, and preset storage manager (`src/openrgb_ring_synth/compositor/`, `presets/` — KSL-03).
- Integrated real-time loop, HTTP/WebSocket server, Web UI assets, and CLI entrypoint (`src/openrgb_ring_synth/web/`, `engine.py`, `cli.py` — KSL-04).
- Raw USB HID, SMBus, or I2C access (forbidden by Ultra Kernel #4).
- Git commits or pushes (orchestrator/operator boundary).

---

## 3. Authorized File Plan

### Files to Create
- `src/openrgb_ring_synth/__init__.py`
- `src/openrgb_ring_synth/models.py`
- `src/openrgb_ring_synth/topology/__init__.py`
- `src/openrgb_ring_synth/topology/geometry.py`
- `src/openrgb_ring_synth/topology/store.py`
- `src/openrgb_ring_synth/sdk/__init__.py`
- `src/openrgb_ring_synth/sdk/protocol.py`
- `src/openrgb_ring_synth/sdk/client.py`
- `src/openrgb_ring_synth/sdk/mock_server.py`
- `tests/test_models.py`
- `tests/test_topology.py`
- `tests/test_sdk_protocol.py`
- `tests/test_sdk_client.py`
- `receipts/ksl01_stage2_build.md`

### Files to Modify
- None (preserve `pyproject.toml`, `UKSLMap.md`, `contracts/`, `Standards.md`, `AGENTS.md`, `CLAUDE.md`, `.gitignore`, `README.md` untouched).

---

## 4. Architecture & Interface Design Notes

1. **Zero-Bleed Contract Enforcement at Schema Boundary:**
   - `BlendMode` restricts layer compositing modes to `replace` (default) and `fade_black`.
   - `RgbColor` enforces discrete 8-bit channels with strict hex `#RRGGBB` formatting and gamma/scaling helpers that preserve color purity.
2. **Ring Geometry Semantics:**
   - For `is_ring=True`, `start_offset` defines logical position `0` on the physical ring; `reverse=False` steps `(start_offset + k) % n` and `reverse=True` steps `(start_offset - k) % n`, keeping the 12-o'clock anchor consistent when flipping direction.
   - `resolve_zone_rings(topology, "all")` returns individual `RingZone` objects so downstream circular effects (`AudioComet`) orbit each ring independently without flattening rings into a 1D strip.
3. **OpenRGB Wire Protocol Compatibility (v0–v4):**
   - Header is exact little-endian `<4sIII` with magic `b"ORGB"`.
   - Negotiating up to protocol version `4` ensures exact, deterministic wire compatibility with OpenRGB `0.5` through `1.1` (installed host binary is OpenRGB `1.1`, which honors client-negotiated version `4`).
   - `UPDATELEDS` (1050) and `UPDATEZONELEDS` (1051) include OpenRGB's leading `uint32 data_size` (inclusive of itself) + `uint16 num_colors` + 4-byte `RGB0` color entries; `UPDATESINGLELED` (1052) uses exact 8-byte `<iBBBB` payload; `UPDATEMODE` (1101) uses `data_size` + `mode_idx` + version-matched `ModeData`.
   - `OpenRGBClient` degrades cleanly when OpenRGB SDK Server is offline, applies exponential backoff on reconnect attempts, and auto-reselects `Direct` mode upon reconnection when pushing frames.

---

## 5. Planned Verification & Receipts

- **Local Verification Command:**
  - `.venv/bin/python -m pytest -v`
- **Acceptance Coverage:**
  - Shared contract validation & JSON serialization round-trips.
  - Circular ring wrap-around math (forward/reverse/rotated/negative indices/normalized angle/seam distance) & linear fallback.
  - Default Halo² topology creation & atomic JSON save/load persistence.
  - OpenRGB binary protocol framing & `ControllerData` round-trips across protocol versions `0..4`.
  - Real-socket TCP integration against `MockOpenRGBServer`: negotiation, client name registration, controller query, Direct mode selection, zone/single/all LED updates, LED mapper probes (`highlight_single_led`, `highlight_range`, `blackout`), unsolicited packet handling, and offline/disconnect/backoff/reconnect recovery.
- **Stage 2 Receipt:** `receipts/ksl01_stage2_build.md` recording daily acceptance, environment & `numpy` wheel probe findings, complete file inventory, design notes, and exact fresh `pytest` command + full output.
