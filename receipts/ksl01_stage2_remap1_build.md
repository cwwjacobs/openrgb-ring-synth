# KSL-01 Stage 2 — Local Remap #1 Build & Verification Receipt

- **KSL ID:** `KSL-01` — Core Infra, Shared Contracts, Topology & OpenRGB SDK Transport
- **Date:** 2026-12-13
- **Role:** Field Agent Builder (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6
- **Owning Remap Map:** `receipts/ksl01_stage1_remap1.md`
- **Addressed Audit Signals:** Signal S1 (blocking) & Signal S2 (minor hardening) from `receipts/ksl01_stage3_audit.md`
- **Preserved Receipts:** `receipts/ksl01_stage1_map.md`, `receipts/ksl01_stage2_build.md`, `receipts/ksl01_stage3_audit.md` (untouched)

---

## 1. Daily Contract Acceptance (2026-12-13)

Reaffirmed acceptance of **`contracts/builder_invariants.md`** for **2026-12-13**. All changes stayed strictly inside `receipts/ksl01_stage1_remap1.md`, preserved all existing valid work and receipts, and ran inside `.venv` with zero global installs.

---

## 2. Modified Files & Mapped Fix Summary

Only the two files authorized in `receipts/ksl01_stage1_remap1.md` were modified:

1. **`src/openrgb_ring_synth/sdk/client.py`**
   - **Signal S1 (Wire-Protocol Error State Machine):**
     - Separated pre-send local argument validation and packet encoding from post-send wire I/O across `get_controller_count()`, `get_controller_data()`, `set_custom_mode()`, `update_mode()`, `select_direct_mode()`, `update_leds()`, `update_zone_leds()`, `update_single_led()`, `resize_zone()`, and `push_zone_frame()` so invalid local arguments remain non-destructive to a healthy socket.
     - Caught wire-sourced `OpenRGBProtocolError` in `get_controller_count()` and `get_controller_data()`, invoking `_handle_drop_locked(exc)` (closing the poisoned socket, transitioning to `ConnectionState.OFFLINE`, recording `last_error`, arming reconnect backoff) before re-raising `OpenRGBProtocolError`.
     - Hardened `push_zone_frame(..., ensure_direct=True)` so any `(OSError, OpenRGBError)` raised during `select_direct_mode()` guarantees the socket is closed, state transitions to `OFFLINE`, `last_error` is populated, and reconnect backoff is armed (without double-incrementing failure count when already dropped by `get_controller_data`).
   - **Signal S2 (Parameter Validation & Dead-Socket `connect()` Check):**
     - Added `_require_int`, `_require_float`, and `_require_bool` helpers rejecting `bool` for integer/float arguments, rejecting `NaN`/`Inf`, and enforcing positive timeouts (`connect_timeout`, `io_timeout`, `negotiation_timeout > 0.0`) and valid backoff bounds in `OpenRGBClient.__init__` and all public SDK/probe methods (`port`, `max_protocol_version`, `device_idx`, `zone_idx`, `led_idx`, `total_leds`, `start_idx`, `end_idx`, `new_size`, `mode_idx`, `inclusive`, `ensure_direct`, `force`, `allow_remote`).
     - Updated `connect()` to verify `_check_peer_alive_locked()` before returning `True` on an already-open socket; if the peer socket is dead, closes it and performs a fresh reconnect attempt with clean single-step failure accounting if the server is still offline.
2. **`tests/test_sdk_client.py`**
   - Added `_FaultyOpenRGBPeer` real-socket adversarial peer helper and 6 deterministic regression tests:
     - `test_corrupt_magic_in_get_controller_count_drops_socket_and_recovers`
     - `test_truncated_controller_data_drops_socket_and_arms_backoff`
     - `test_push_zone_frame_corrupt_wire_response_drops_throttles_and_recovers`
     - `test_local_argument_validation_does_not_drop_healthy_socket`
     - `test_strict_init_and_method_parameter_validation`
     - `test_connect_detects_dead_peer_socket_and_recovers`

---

## 3. Fresh Verification Command & Output

**Command:**
```bash
cd /home/operator/Desktop/OpenRGBfanLED && .venv/bin/python -m pytest -v
```

**Observed Output (Fresh Run, Exit Code 0, Verbatim):**
```text
============================= test session starts ==============================
platform linux -- Python 3.14.8, pytest-9.2.0, pluggy-1.7.0 -- /home/operator/Desktop/OpenRGBfanLED/.venv/bin/python
cachedir: .pytest_cache
rootdir: /home/operator/Desktop/OpenRGBfanLED
configfile: pyproject.toml
testpaths: tests
collecting ... 
collected 56 items                                                             

tests/test_models.py::TestRgbColor::test_hex_parse_and_format PASSED     [  1%]
tests/test_models.py::TestRgbColor::test_invalid_hex_rejected[] PASSED   [  3%]
tests/test_models.py::TestRgbColor::test_invalid_hex_rejected[#FFF] PASSED [  5%]
tests/test_models.py::TestRgbColor::test_invalid_hex_rejected[#12345G] PASSED [  7%]
tests/test_models.py::TestRgbColor::test_invalid_hex_rejected[#1234567] PASSED [  8%]
tests/test_models.py::TestRgbColor::test_invalid_hex_rejected[not-a-color] PASSED [ 10%]
tests/test_models.py::TestRgbColor::test_direct_validation_rejects_out_of_range_and_bool PASSED [ 12%]
tests/test_models.py::TestRgbColor::test_clamped_and_scaling_and_gamma PASSED [ 14%]
tests/test_models.py::TestRgbColor::test_openrgb_bytes_and_dict_roundtrip PASSED [ 16%]
tests/test_models.py::TestRingZoneAndTopology::test_ring_zone_validation_and_roundtrip PASSED [ 17%]
tests/test_models.py::TestRingZoneAndTopology::test_topology_validation_and_json_roundtrip PASSED [ 19%]
tests/test_models.py::TestRingZoneAndTopology::test_topology_rejects_reserved_ids_duplicates_and_oob_leds PASSED [ 21%]
tests/test_models.py::TestAudioContracts::test_default_band_configs_and_validation PASSED [ 23%]
tests/test_models.py::TestAudioContracts::test_audio_frame_and_band_signal_roundtrip PASSED [ 25%]
tests/test_models.py::TestAudioContracts::test_audio_frame_rejects_mismatched_band_key PASSED [ 26%]
tests/test_models.py::TestLayerSpecAndPreset::test_layer_spec_defaults_and_zero_bleed_blend_enforcement PASSED [ 28%]
tests/test_models.py::TestLayerSpecAndPreset::test_preset_full_json_roundtrip_and_validation PASSED [ 30%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_handshake_discovery_and_direct_mode_selection PASSED [ 32%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_protocol_version_negotiation_and_v0_fallback PASSED [ 33%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_select_direct_mode_falls_back_to_set_custom_mode PASSED [ 35%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_zone_controller_single_led_and_resize_updates PASSED [ 37%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_led_mapper_probe_helpers PASSED [ 39%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_unsolicited_device_list_updated_packet_handled_cleanly PASSED [ 41%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_offline_degradation_and_deterministic_reconnect_backoff PASSED [ 42%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_mid_session_drop_and_automatic_recovery PASSED [ 44%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_localhost_only_guard PASSED [ 46%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_corrupt_magic_in_get_controller_count_drops_socket_and_recovers PASSED [ 48%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_truncated_controller_data_drops_socket_and_arms_backoff PASSED [ 50%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_push_zone_frame_corrupt_wire_response_drops_throttles_and_recovers PASSED [ 51%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_local_argument_validation_does_not_drop_healthy_socket PASSED [ 53%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_strict_init_and_method_parameter_validation PASSED [ 55%]
tests/test_sdk_client.py::TestOpenRGBClientRealSockets::test_connect_detects_dead_peer_socket_and_recovers PASSED [ 57%]
tests/test_sdk_protocol.py::TestHeaderFraming::test_pack_and_unpack_header PASSED [ 58%]
tests/test_sdk_protocol.py::TestHeaderFraming::test_header_rejects_bad_magic_and_wrong_size PASSED [ 60%]
tests/test_sdk_protocol.py::TestControllerDataCodecs::test_controller_data_roundtrip_across_protocol_versions[0] PASSED [ 62%]
tests/test_sdk_protocol.py::TestControllerDataCodecs::test_controller_data_roundtrip_across_protocol_versions[1] PASSED [ 64%]
tests/test_sdk_protocol.py::TestControllerDataCodecs::test_controller_data_roundtrip_across_protocol_versions[2] PASSED [ 66%]
tests/test_sdk_protocol.py::TestControllerDataCodecs::test_controller_data_roundtrip_across_protocol_versions[3] PASSED [ 67%]
tests/test_sdk_protocol.py::TestControllerDataCodecs::test_controller_data_roundtrip_across_protocol_versions[4] PASSED [ 69%]
tests/test_sdk_protocol.py::TestControllerDataCodecs::test_truncated_controller_payload_raises_protocol_error PASSED [ 71%]
tests/test_sdk_protocol.py::TestCommandPayloads::test_update_leds_wire_format PASSED [ 73%]
tests/test_sdk_protocol.py::TestCommandPayloads::test_update_zone_leds_wire_format PASSED [ 75%]
tests/test_sdk_protocol.py::TestCommandPayloads::test_update_single_led_and_resize_zone_wire_format PASSED [ 76%]
tests/test_sdk_protocol.py::TestCommandPayloads::test_update_mode_payload_roundtrip[0] PASSED [ 78%]
tests/test_sdk_protocol.py::TestCommandPayloads::test_update_mode_payload_roundtrip[3] PASSED [ 80%]
tests/test_sdk_protocol.py::TestCommandPayloads::test_update_mode_payload_roundtrip[4] PASSED [ 82%]
tests/test_topology.py::TestCircularRingGeometry::test_logical_order_forward_reverse_and_start_offset PASSED [ 83%]
tests/test_topology.py::TestCircularRingGeometry::test_resolve_index_wraps_seamlessly PASSED [ 85%]
tests/test_topology.py::TestCircularRingGeometry::test_normalized_angle_lookup_and_positions PASSED [ 87%]
tests/test_topology.py::TestCircularRingGeometry::test_circular_distances_and_comet_trailing_across_seam PASSED [ 89%]
tests/test_topology.py::TestCircularRingGeometry::test_linear_zone_does_not_wrap PASSED [ 91%]
tests/test_topology.py::TestZoneResolutionAndStarterTopologies::test_default_halo2_and_zone_resolution PASSED [ 92%]
tests/test_topology.py::TestZoneResolutionAndStarterTopologies::test_multi_halo2_topology PASSED [ 94%]
tests/test_topology.py::TestZoneResolutionAndStarterTopologies::test_resolve_zone_leds_deduplicates_shared_indices PASSED [ 96%]
tests/test_topology.py::TestAtomicTopologyPersistence::test_save_load_and_load_or_create PASSED [ 98%]
tests/test_topology.py::TestAtomicTopologyPersistence::test_load_topology_rejects_corrupt_json PASSED [100%]

============================== 56 passed in 0.87s ==============================
```

---

## 4. Unverified Boundaries

- **Live OpenRGB SDK Hardware Output (`127.0.0.1:6742`):** Remains unverified in KSL-01 (SDK Server offline; all real-socket tests ran against `MockOpenRGBServer` and `_FaultyOpenRGBPeer`).
- **Git State:** No `git commit` or `git push` executed.
