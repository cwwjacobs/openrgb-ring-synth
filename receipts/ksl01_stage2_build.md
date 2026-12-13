# KSL-01 Stage 2 — Build & Verification Receipt

- **KSL ID:** `KSL-01` — Core Infra, Shared Contracts, Topology & OpenRGB SDK Transport
- **Date:** 2026-12-13
- **Role:** Field Agent Builder (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6
- **Owning Stage 1 Map:** `receipts/ksl01_stage1_map.md`
- **Local Remaps:** None (Stage 2 executed strictly inside `receipts/ksl01_stage1_map.md`).

---

## 1. Daily Contract Acceptance (2026-12-13)

Explicitly accepted **`contracts/builder_invariants.md`** in full for **2026-12-13**, together with the Ultra Kernel in `UKSLMap.md`, `Standards.md`, and Terminus Protocol U-KSL Core Canon v0.6. All code was built strictly within `receipts/ksl01_stage1_map.md` inside `.venv`, with zero global installs and zero `--break-system-packages`.

---

## 2. Environment Setup & Python 3.14 `numpy` Wheel Probe

- **Virtual Environment:** `/home/operator/Desktop/OpenRGBfanLED/.venv` (`Python 3.14.8`)
- **Install Command:**
  ```bash
  cd /home/operator/Desktop/OpenRGBfanLED && python3 -m venv .venv && . .venv/bin/activate && pip install -e '.[test]'
  ```
- **Installed Packages:** `openrgb-ring-synth-0.1.0` (editable), `pytest-9.2.0` (`iniconfig-2.3.1`, `packaging-26.4`, `pluggy-1.7.0`, `pygments-2.21.0`).
- **Runtime Dependencies (`pyproject.toml`):** Kept at `dependencies = []` (zero external runtime dependencies for KSL-01).
- **Non-Mutating `numpy` Wheel Availability Probe (for KSL-02 planning):**
  - Command: `.venv/bin/pip install --dry-run --only-binary=:all: numpy`
  - Result: **Prebuilt `cp314` wheel IS available** (`numpy-2.5.5-cp314-cp314-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl`, cached). `numpy` was **not** installed into `.venv` during KSL-01; KSL-02 may either stay zero-dependency with a pure-Python radix-2 FFT or cleanly adopt the prebuilt `numpy` wheel without native compilation risk.

---

## 3. Created / Modified File Inventory

### Created (All Authorized in `receipts/ksl01_stage1_map.md`)
- `src/openrgb_ring_synth/__init__.py` — Package version and top-level contract re-exports.
- `src/openrgb_ring_synth/models.py` — Validated, JSON-serializable shared contracts (`BlendMode`, `RgbColor`, `BLACK`, `WHITE`, `RingZone`, `Topology`, `BandConfig`, `default_band_configs`, `BandSignal`, `AudioFrame`, `LayerSpec`, `Preset`).
- `src/openrgb_ring_synth/topology/__init__.py` — Topology subsystem public exports.
- `src/openrgb_ring_synth/topology/geometry.py` — Circular ring wrap-around math (`logical_order`, `resolve_index`, `led_at_angle`, `led_angle`, `ring_positions`, `angular_distance`, `signed_circular_delta`, `trailing_distance`) and zone resolution (`resolve_zone_rings`, `resolve_zone_leds` supporting exact `ring.id`, virtual `"all"`, and `"group:<group>"`).
- `src/openrgb_ring_synth/topology/store.py` — Cooler Master MF120 Halo2 dual-loop starter topology (`create_default_halo2_topology`, `create_multi_halo2_topology`) and atomic JSON persistence (`save_topology`, `load_topology`, `load_or_create_topology`).
- `src/openrgb_ring_synth/sdk/__init__.py` — OpenRGB SDK transport public exports.
- `src/openrgb_ring_synth/sdk/protocol.py` — Pure OpenRGB SDK binary wire protocol (`ORGB` magic, `<4sIII` header, protocol versions `0..4`, full `ControllerData` / `ModeData` / `ZoneData` / `MatrixMap` / `SegmentData` / `LedData` encode/decode, and `UpdateMode` / `UpdateLEDs` / `UpdateZoneLEDs` / `UpdateSingleLED` / `ResizeZone` codecs).
- `src/openrgb_ring_synth/sdk/client.py` — Thread-safe localhost-guarded `OpenRGBClient` (`127.0.0.1:6742`, `TCP_NODELAY`, protocol negotiation up to v4 with v0 fallback, `SET_CLIENT_NAME`, controller discovery, Direct mode selection, zone/controller/single LED updates, `push_zone_frame`, unsolicited `DEVICE_LIST_UPDATED` draining, deterministic exponential reconnect backoff, graceful offline degradation, and LED mapper probe helpers `highlight_single_led` / `highlight_range` / `highlight_indices` / `blackout`).
- `src/openrgb_ring_synth/sdk/mock_server.py` — Reusable localhost threaded TCP `MockOpenRGBServer` + `make_default_asus_controller` for KSL-01 and KSL-04 integration testing.
- `tests/test_models.py` — Contract validation, hex color parsing/clamping/gamma, zero-bleed blend enforcement, and JSON serialization round-trip tests.
- `tests/test_topology.py` — Circular wrap-around indexing, reverse/offset anchor math, seam trailing distance, linear fallback, zone/group resolution, starter topologies, and atomic persistence tests.
- `tests/test_sdk_protocol.py` — Binary framing, header validation, `ControllerData` v0..v4 round-trips, matrix/segment codecs, and command payload exact wire-size tests.
- `tests/test_sdk_client.py` — Real-socket TCP integration tests covering handshake, v4/v3/v0 negotiation, Direct mode selection & `SetCustomMode` fallback, zone/controller/single LED updates, LED mapper probes, unsolicited event packets, offline degradation, exponential backoff, mid-session drop/reconnect recovery, and localhost-only guard.
- `receipts/ksl01_stage1_map.md` — KSL-01 Stage 1 Local Map.
- `receipts/ksl01_stage2_build.md` — This Stage 2 Build & Verification Receipt.

### Modified
- None (`pyproject.toml`, `UKSLMap.md`, `contracts/`, `Standards.md`, `AGENTS.md`, `CLAUDE.md`, `.gitignore`, `README.md` untouched).

---

## 4. Architecture & Handoff Notes for Downstream KSLs

- **KSL-02 (Audio & DSP):** Consumes `BandConfig`, `default_band_configs()`, `BandSignal`, and `AudioFrame` (`AudioFrame.silent(...)`, `frame.band(band_id)`) directly from `openrgb_ring_synth.models`.
- **KSL-03 (Layers & Zero-Bleed Compositor):**
  - Consumes `RgbColor` (`scaled`, `with_gamma`, `to_hex`), `BlendMode` (`REPLACE`, `FADE_BLACK`), `LayerSpec`, `Preset`, `Topology`, `AudioFrame`.
  - Consumes `resolve_zone_rings(topology, layer.zone_id)`, `logical_order(ring)`, `ring_positions(ring)`, and `trailing_distance(ring, led_pos, head_pos, direction=...)` so `AudioComet` orbits every circular ring seamlessly across the `0 <-> n-1` seam.
- **KSL-04 (Engine Loop, Interactive LED Mapper & Web UI):**
  - Consumes `OpenRGBClient` (`push_zone_frame`, `highlight_single_led`, `highlight_range`, `highlight_indices`, `blackout`, `connection_state`, `last_error`), `load_or_create_topology` / `save_topology`, and `MockOpenRGBServer` for headless integration tests.
  - Note on host OpenRGB version: Host binary `/usr/bin/openrgb` is `OpenRGB 1.1`. `OpenRGBClient` negotiates up to protocol version `4`, which OpenRGB `0.9`–`1.1` all support with deterministic wire layout.

---

## 5. Fresh Verification Command & Output

**Command:**
```bash
cd /home/operator/Desktop/OpenRGBfanLED && .venv/bin/python -m pytest -v
```

**Output (Fresh Run, Exit Code 0):**
```text
============================= test session starts ==============================
platform linux -- Python 3.14.8, pytest-9.2.0, pluggy-1.7.0 -- /home/operator/Desktop/OpenRGBfanLED/.venv/bin/python
cachedir: .pytest_cache
rootdir: /home/operator/Desktop/OpenRGBfanLED
configfile: pyproject.toml
testpaths: tests
collecting ... 
collected 50 items                                                             

tests/test_models.py::TestRgbColor::test_hex_parse_and_format PASSED     [  2%]
tests/test_models.py::TestRgbColor::test_invalid_hex_rejected[] PASSED   [  4%]
tests/test_models.py::TestRgbColor::test_invalid_hex_rejected[#FFF] PASSED [  6%]
tests/test_models.py::TestRgbColor::test_invalid_hex_rejected[#12345G] PASSED [  8%]
tests/test_models.py::TestRgbColor::test_invalid_hex_rejected[#1234567] PASSED [ 10%]
tests/test_models.py::TestRgbColor::test_invalid_hex_rejected[not-a-color] PASSED [ 12%]
tests/test_models.py::TestRgbColor::test_direct_validation_rejects_out_of_range_and_bool PASSED [ 14%]
tests/test_models.py::TestRgbColor::test_clamped_and_scaling_and_gamma PASSED [ 16%]
tests/test_models.py::TestRgbColor::test_openrgb_bytes_and_dict_roundtrip PASSED [ 18%]
tests/test_models.py::TestRingZoneAndTopology::test_ring_zone_validation_and_roundtrip PASSED [ 20%]
tests/test_models.py::TestRingZoneAndTopology::test_topology_validation_and_json_roundtrip PASSED [ 22%]
tests/test_models.py::TestRingZoneAndTopology::test_topology_rejects_reserved_ids_duplicates_and_oob_leds PASSED [ 24%]
tests/test_models.py::TestAudioContracts::test_default_band_configs_and_validation PASSED [ 26%]
tests/test_models.py::TestAudioContracts::test_audio_frame_and_band_signal_roundtrip PASSED [ 28%]
tests/test_models.py::TestAudioContracts::test_audio_frame_rejects_mismatched_band_key PASSED [ 30%]
tests/test_models.py::TestLayerSpecAndPreset::test_layer_spec_defaults_and_zero_bleed_blend_enforcement PASSED [ 32%]
tests/test_models.py::TestLayerSpecAndPreset::test_preset_full_json_roundtrip_and_validation PASSED [ 34%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_handshake_discovery_and_direct_mode_selection PASSED [ 36%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_protocol_version_negotiation_and_v0_fallback PASSED [ 38%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_select_direct_mode_falls_back_to_set_custom_mode PASSED [ 40%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_zone_controller_single_led_and_resize_updates PASSED [ 42%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_led_mapper_probe_helpers PASSED [ 44%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_unsolicited_device_list_updated_packet_handled_cleanly PASSED [ 46%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_offline_degradation_and_deterministic_reconnect_backoff PASSED [ 48%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_mid_session_drop_and_automatic_recovery PASSED [ 50%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_localhost_only_guard PASSED [ 52%]
tests/test_sdk_protocol.py::TestHeaderFraming::test_pack_and_unpack_header PASSED [ 54%]
tests/test_sdk_protocol.py::TestHeaderFraming::test_header_rejects_bad_magic_and_wrong_size PASSED [ 56%]
tests/test_sdk_protocol.py::TestControllerDataCodecs::test_controller_data_roundtrip_across_protocol_versions[0] PASSED [ 58%]
tests/test_sdk_protocol.py::TestControllerDataCodecs::test_controller_data_roundtrip_across_protocol_versions[1] PASSED [ 60%]
tests/test_sdk_protocol.py::TestControllerDataCodecs::test_controller_data_roundtrip_across_protocol_versions[2] PASSED [ 62%]
tests/test_sdk_protocol.py::TestControllerDataCodecs::test_controller_data_roundtrip_across_protocol_versions[3] PASSED [ 64%]
tests/test_sdk_protocol.py::TestControllerDataCodecs::test_controller_data_roundtrip_across_protocol_versions[4] PASSED [ 66%]
tests/test_sdk_protocol.py::TestControllerDataCodecs::test_truncated_controller_payload_raises_protocol_error PASSED [ 68%]
tests/test_sdk_protocol.py::TestCommandPayloads::test_update_leds_wire_format PASSED [ 70%]
tests/test_sdk_protocol.py::TestCommandPayloads::test_update_zone_leds_wire_format PASSED [ 72%]
tests/test_sdk_protocol.py::TestCommandPayloads::test_update_single_led_and_resize_zone_wire_format PASSED [ 74%]
tests/test_sdk_protocol.py::TestCommandPayloads::test_update_mode_payload_roundtrip[0] PASSED [ 76%]
tests/test_sdk_protocol.py::TestCommandPayloads::test_update_mode_payload_roundtrip[3] PASSED [ 78%]
tests/test_sdk_protocol.py::TestCommandPayloads::test_update_mode_payload_roundtrip[4] PASSED [ 80%]
tests/test_topology.py::TestCircularRingGeometry::test_logical_order_forward_reverse_and_start_offset PASSED [ 82%]
tests/test_topology.py::TestCircularRingGeometry::test_resolve_index_wraps_seamlessly PASSED [ 84%]
tests/test_topology.py::TestCircularRingGeometry::test_normalized_angle_lookup_and_positions PASSED [ 86%]
tests/test_topology.py::TestCircularRingGeometry::test_circular_distances_and_comet_trailing_across_seam PASSED [ 88%]
tests/test_topology.py::TestCircularRingGeometry::test_linear_zone_does_not_wrap PASSED [ 90%]
tests/test_topology.py::TestZoneResolutionAndStarterTopologies::test_default_halo2_and_zone_resolution PASSED [ 92%]
tests/test_topology.py::TestZoneResolutionAndStarterTopologies::test_multi_halo2_topology PASSED [ 94%]
tests/test_topology.py::TestZoneResolutionAndStarterTopologies::test_resolve_zone_leds_deduplicates_shared_indices PASSED [ 96%]
tests/test_topology.py::TestAtomicTopologyPersistence::test_save_load_and_load_or_create PASSED [ 98%]
tests/test_topology.py::TestAtomicTopologyPersistence::test_load_topology_rejects_corrupt_json PASSED [100%]

============================== 50 passed in 0.65s ==============================
```

---

## 6. Explicit Unverified Boundaries & Caveats

- **Live OpenRGB SDK Hardware Output:** Unverified in KSL-01 (OpenRGB SDK Server on `127.0.0.1:6742` is offline per `receipts/ultra_stage1_approval.md`; all transport & protocol tests ran against live localhost TCP sockets via `MockOpenRGBServer`). Live hardware smoke verification belongs to Ultra Stage 3 when OpenRGB SDK Server is enabled.
- **Git State:** No `git commit` or `git push` was run.
