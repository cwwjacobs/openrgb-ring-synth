# KSL-01 Stage 3 — Audit & Verification Receipt

- **KSL ID:** `KSL-01` — Core Infra, Shared Contracts, Topology & OpenRGB SDK Transport
- **Date:** 2026-12-13
- **Role:** Field Agent Auditor (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6
- **Audited Receipts:** `receipts/ksl01_stage1_map.md`, `receipts/ksl01_stage2_build.md`
- **Governing Documents Read:** `UKSLMap.md`, `contracts/auditor_invariants.md`, `contracts/builder_invariants.md`, `Standards.md`
- **Verdict:** **FAIL** (Route to **KSL-01 Stage 1 — Local Remap**)

---

## 1. Daily Contract Acceptance (2026-12-13)

I explicitly accept **`contracts/auditor_invariants.md`** in full for **2026-12-13**, together with the Ultra Kernel in `UKSLMap.md`, `contracts/builder_invariants.md`, `Standards.md`, and Terminus Protocol U-KSL Core Canon v0.6. I checked Stage 2 adherence first, executed fresh verification and adversarial challenge commands inside `.venv`, made **zero edits** to production code, configs, or tests, and report all findings and unverified boundaries honestly.

---

## 2. Stage 2 Adherence Check (First Gate)

| Check Area | Governing Source | Result | Evidence |
| --- | --- | --- | --- |
| Authorized File Scope & Untouched Governance Files | `receipts/ksl01_stage1_map.md` §3, `builder_invariants.md` §2 | **PASS** | `git status --short --untracked-files=all` confirms 0 tracked files modified (`pyproject.toml`, `UKSLMap.md`, `contracts/`, `Standards.md`, `AGENTS.md`, `CLAUDE.md`, `.gitignore`, `README.md` untouched) and exact match to the 14 authorized created files. |
| Explicit Exclusions Respected | `receipts/ksl01_stage1_map.md` §2 | **PASS** | No code under `audio/`, `compositor/`, `web/`, `presets/`, `engine.py`, or `cli.py`; no git commit/push executed. |
| Local `.venv` Isolation & Dependencies | `UKSLMap.md` Kernel #6, `builder_invariants.md` §4, `Standards.md` §1 | **PASS** | `.venv` uses Python 3.14.8, editable install of `openrgb-ring-synth 0.1.0`, `pytest 9.2.0` installed strictly in `.venv`; `pyproject.toml` retains `dependencies = []`. |
| Hardware Safety Boundary (No Raw USB HID / I2C / SMBus) | `UKSLMap.md` Kernel #4, `builder_invariants.md` §3 | **PASS** | AST import & regex scan across all 9 `src/` modules found zero raw HID/I2C/SMBus/ioctl/ctypes/subprocess imports or device access (`mock_server.py:176` has only a simulated metadata string `location="HID: /dev/hidraw0"`). |
| Localhost-Only OpenRGB SDK Guard | `UKSLMap.md` Kernel #4, `ksl01_stage1_map.md` §2 | **PASS** | `OpenRGBClient` and `MockOpenRGBServer` reject non-localhost hosts by default (`192.168.1.5`, `0.0.0.0`, `10.0.0.1`, `127.0.0.2`, `example.com`, whitespace-padded hosts). *(Design note: `allow_remote: bool = False` override exists as mapped in Stage 1.)* |
| Zero-Bleed Color & Blend Mode Contract | `UKSLMap.md` Kernel #3, `builder_invariants.md` §3, `Standards.md` §3 | **PASS** | `BlendMode` allows only `replace` (default) and `fade_black`; `screen`, `additive`, `multiply`, etc. raise `ValueError`. `RgbColor` enforces discrete 8-bit channels, strict `#RRGGBB` parsing, `scaled()`, and `with_gamma()`. |
| Ring-Aware Circular Geometry & Atomic Topology Store | `UKSLMap.md` Kernel #5, `Standards.md` §3 | **PASS** | True modulo wrap-around (`logical_order`, `resolve_index`, `led_at_angle`, `angular_distance`, `signed_circular_delta`, `trailing_distance`), 12-o'clock anchor preservation on `reverse=True`, linear non-wrapping fallback (`is_ring=False`), Halo² 24-LED starter topology, and `mkstemp` + `fsync` + `os.replace` atomic JSON save. |
| Clean Modularity, Type Discipline & Zero-Side-Effect Imports | `UKSLMap.md` Kernel #1, `builder_invariants.md` §1, `Standards.md` §1 | **PASS** | Clean separation across `models.py`, `topology/{geometry,store}.py`, and `sdk/{protocol,client,mock_server}.py`; explicit annotations and frozen dataclasses; all 9 modules import cleanly in isolated processes with zero side effects or extra threads. |
| Transport Error & Reconnect Resilience | `UKSLMap.md` Kernel #4, `ksl01_stage1_map.md` §2 | **FAIL** | **Signal S1:** Corrupt/malformed OpenRGB wire frames (`OpenRGBProtocolError`) in `get_controller_count()`, `get_controller_data()`, and `push_zone_frame(..., ensure_direct=True)` leave the poisoned TCP socket open, `is_connected=True`, `connection_state=CONNECTED`, `last_error=None`, and `next_reconnect_at=0.0` (zero backoff / zero recovery). See §5. |
| Required Stage 1 & Stage 2 Receipts | `UKSLMap.md` §7 | **PASS** | `receipts/ksl01_stage1_map.md` and `receipts/ksl01_stage2_build.md` both present with daily contract acceptance (2026-12-13), file inventory, `numpy` cp314 wheel probe, and fresh pytest output. |

---

## 3. Fresh Verification Command Outputs

### 3.1 Environment & Unit/Integration Test Suite
**Exact Command:**
```bash
cd /home/operator/Desktop/OpenRGBfanLED && .venv/bin/python --version && .venv/bin/python -m pip list && .venv/bin/python -m pytest -v
```

**Observed Output (Exit Code `0`, Verbatim):**
```text
Python 3.14.8
Package            Version Editable project location
------------------ ------- ------------------------------------
iniconfig          2.3.1
openrgb-ring-synth 0.1.0   /home/operator/Desktop/OpenRGBfanLED
packaging          26.4
pip                26.2.1
pluggy             1.7.0
Pygments           2.21.0
pytest             9.2.0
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

============================== 50 passed in 0.59s ==============================
```

### 3.2 Git Scope & Static Import/Safety Audit
**Command:**
```bash
cd /home/operator/Desktop/OpenRGBfanLED && git status --short --untracked-files=all
```
Result: 0 modified tracked files; 16 untracked files matching the 14 KSL-01 authorized files + `receipts/ksl01_stage1_map.md` + `receipts/ultra_stage1_approval.md`.

**Static AST & Pattern Scan (`.venv/bin/python`):**
- Scanned all 9 files in `src/openrgb_ring_synth/`.
- Zero forbidden imports (`hid`, `hidapi`, `usb`, `smbus`, `fcntl`, `ctypes`, `subprocess`, audio libs) and zero third-party runtime imports.
- Single regex match: `src/openrgb_ring_synth/sdk/mock_server.py:176` (`location="HID: /dev/hidraw0"` — passive descriptive metadata in mock `ControllerData`).

---

## 4. Adversarial / Challenge Test Results

All challenge scripts ran read-only via `.venv/bin/python`.

| # | Challenge Test | Outcome | Observed Result |
| --- | --- | --- | --- |
| 1 | Non-localhost OpenRGB host rejection (`192.168.1.5`, `0.0.0.0`, `10.0.0.1`, `127.0.0.2`, `example.com`, `""`, padded whitespace) | **PASS** | All 8 non-localhost strings raised `ValueError` on both `OpenRGBClient` and `MockOpenRGBServer`. |
| 2 | Muddy blend modes (`screen`, `additive`, `add`, `multiply`, `overlay`, `lighten`, `linear`, `REPLACE`, `""`, `123`) & invalid hex colors (`""`, `#FFF`, `#12345`, `#1234567`, `#12345G`, `##123456`, `0x123456`, `rgb(0,0,0)`, multiline, non-str) | **PASS** | All rejected with `ValueError` / `TypeError`. |
| 3 | Circular ring boundary wrap-around (`-1`, `-16`, `-1000`, `+16`, `+1000`, `start_offset` pos/neg, `reverse=True`, `is_ring=False`, 1-LED ring/strip, `NaN`/`inf`/`bool`, linear `led_at_angle(led_angle(k))` round-trip) | **PASS** | All circular wrap, anchor preservation, linear non-wrapping/clamping, and invalid-argument checks passed cleanly. |
| 4A | Exhaustive byte-by-byte truncation of `ControllerData` at every cut `0..len-1` across protocol v0..v4 + bad magic + `data_size > 16 MiB` | **PASS** | Every truncated/corrupt buffer raised `OpenRGBProtocolError`. |
| 4B-1/2 | Live TCP socket drop mid-header (6/16 bytes) and mid-payload (12/200 bytes) + clean reconnect to `MockOpenRGBServer` | **PASS** | Client raised `OpenRGBConnectionError`, transitioned to `OFFLINE`, armed backoff, and reconnected cleanly once server came up. |
| 4B-3/4/5 | Live TCP peer sending corrupt header magic (`b"JUNK"`, `b"NOPE"`) or truncated `ControllerData` payload during `get_controller_count()` / `push_zone_frame(ensure_direct=True)` | **FAIL** | **Reproduced Signal S1:** `get_controller_count()` raised `OpenRGBProtocolError` while leaving `is_connected=True`, `state='connected'`, `last_error=None`. `push_zone_frame()` returned `False` across 5 consecutive frames while reporting `is_connected=True`, `state='connected'`, `last_error=None`, `next_reconnect_at=0.0` — hammering 5 unthrottled requests onto the poisoned socket with zero backoff and no recovery! |
| 4B-6 | Corrupt unsolicited packet arriving before `push_zone_frame()` | **PASS** | `_check_peer_alive_locked()` caught `OpenRGBProtocolError`, closed socket, set `state='offline'`, recorded `last_error`, and armed backoff (`600.5`). |
| 5 | Out-of-bounds LED indices on `Topology` (`24`, `25`, `999`, `-1`, `bool`) and `highlight_single_led` / `highlight_range` (`-1`, `24`, `100`, `bool`, `total_leds<=0`, inverted range) | **PASS** *(with S2 note)* | All integer OOB LED indices rejected with `ValueError` / `IndexError`; however `bool` passed for `total_leds` (`blackout`) and `start_idx` (`highlight_range`) was accepted — captured in Signal S2. |
| 6 | Clean isolated importability of all 9 modules in `openrgb_ring_synth` | **PASS** | All 9 modules imported in fresh subprocesses with exit code 0, empty stdout/stderr, and `threading.active_count() == 1`. |
| 7 | Constructor & boundary fuzzing (`OpenRGBClient` `port=True`, `reconnect_initial_delay=NaN`, `connect_timeout=-1.0`, `connect()` on dead peer, `MatrixMap` dimension mismatch) | **MINOR FINDINGS** | Captured in Signal S2 and non-blocking design observations below. |

---

## 5. Itemized Defects (Signals) & Routing

### Signal S1 *(Blocking — Owning Stage 1: `KSL-01 Stage 1`)*
- **Defect:** Corrupt/malformed OpenRGB wire frames (`OpenRGBProtocolError`) leave `OpenRGBClient` with a poisoned open socket, false `CONNECTED` telemetry, `last_error=None`, and zero reconnect backoff.
- **Locations:**
  - `src/openrgb_ring_synth/sdk/client.py:346-358` (`get_controller_count`)
  - `src/openrgb_ring_synth/sdk/client.py:359-377` (`get_controller_data`)
  - `src/openrgb_ring_synth/sdk/client.py:486-504` (`push_zone_frame`)
- **Concrete Evidence:**
  - `get_controller_count()` and `get_controller_data()` catch only `(OSError, OpenRGBConnectionError)` around the wire read/decode path, omitting wire-sourced `OpenRGBProtocolError`. When a peer sends corrupt magic or truncated `ControllerData`, the socket is never closed and `_handle_drop_locked(exc)` is never called (`is_connected=True`, `connection_state='connected'`, `last_error=None`).
  - `push_zone_frame(..., ensure_direct=True)` catches `(OSError, OpenRGBError)` around `self.select_direct_mode(device_idx)` and returns `False` without dropping the socket or recording failure. In a 5-frame reproduction against a corrupting TCP peer, `push_zone_frame()` hammered 5 unthrottled requests onto the poisoned socket while returning `(False, is_connected=True, state='connected', last_error=None, next_reconnect_at=0.0)` on every frame.
  - Note: Pre-send local argument validation errors (e.g., `get_controller_data(-1)` failing in `pack_packet` before socket I/O) should remain non-destructive to a healthy socket; wire receive/decode `OpenRGBProtocolError` (and any `OpenRGBError` caught during wire I/O inside `push_zone_frame`) must invoke `_handle_drop_locked(exc)` so the poisoned socket closes, `connection_state` transitions to `OFFLINE`, `last_error` is populated, and exponential reconnect backoff activates (matching `connect()`, `_check_peer_alive_locked()`, and `_send_push_packet()`).
- **Routing:** Return to **`KSL-01 Stage 1`** for an unattended **Local Remap** (Failure Ladder Step 2 — strictly inside the Ultra Map contract, no Ultra escalation required). Add deterministic real-socket regression tests covering corrupt magic / truncated `ControllerData` frames on `get_controller_count()`, `get_controller_data()`, and `push_zone_frame()` verifying drop, `OFFLINE` state, `last_error`, backoff, and clean recovery.

### Signal S2 *(Minor Validation Hardening — Owning Stage 1: `KSL-01 Stage 1`, bundle into Local Remap)*
- **Defect:** Inconsistent `bool` / finite / positive parameter validation in `OpenRGBClient` compared to the strict validation discipline used in `models.py` and `topology/geometry.py`.
- **Locations:**
  - `src/openrgb_ring_synth/sdk/client.py:61-93` (`OpenRGBClient.__init__`): accepts `port=True`, `connect_timeout=-1.0`, `reconnect_initial_delay=math.nan`.
  - `src/openrgb_ring_synth/sdk/client.py:509-601` (`highlight_indices`, `highlight_range`, `blackout`): accepts `bool` for `total_leds`, `start_idx`, `end_idx`.
  - `src/openrgb_ring_synth/sdk/client.py:160-169` (`connect()`): when `self._sock is not None`, returns `True` immediately without verifying `_check_peer_alive_locked()`, unlike `ensure_connected()`.
- **Routing:** Bundle cleanly into the **`KSL-01 Stage 1`** Local Remap alongside Signal S1.

### Non-Blocking Observations (Informational Only)
- `models.py`: `AudioFrame.bands` and `LayerSpec.params` are standard `dict`s on `frozen=True` dataclasses (mutating the dict/nested lists in-place is possible); acceptable for JSON ergonomics if downstream KSLs treat them as immutable.
- `sdk/protocol.py`: `encode_controller_data()` does not validate `len(matrix_map.map_indices) == height * width` before encoding (`decode_controller_data` correctly catches the mismatch).
- `sdk/mock_server.py:267`: `MockOpenRGBServer` allows `host="::1"` in `__init__` but hardcodes `socket.AF_INET` in `start()`.

---

## 6. Explicit Unverified Boundaries

- **Live OpenRGB SDK Hardware Output (`127.0.0.1:6742`):** **Unverified** — OpenRGB SDK Server is offline per `receipts/ultra_stage1_approval.md`. All TCP transport checks ran against live localhost sockets (`MockOpenRGBServer` and adversarial TCP peers). Live hardware smoke testing belongs to Ultra Stage 3 once OpenRGB SDK Server is enabled.
- **Downstream Subsystems (`KSL-02`, `KSL-03`, `KSL-04`):** Not yet built; PipeWire audio capture, multi-band FFT/onset DSP, compositor/layers, and Web UI remain unverified until their respective KSLs and Ultra Stage 3 execute.
- **Git Commit / Push:** Out of scope for KSL-01; repository changes remain uncommitted in the working tree.

---

## 7. Final Verdict

**FAIL** — Although KSL-01's overall architecture, shared contracts, circular ring math, atomic topology store, OpenRGB binary codecs, and adherence to Stage 1 scope are high quality (and all 50 existing tests pass freshly), adversarial TCP fault injection exposed a deterministic transport state-machine defect (**Signal S1**) in `OpenRGBClient` where corrupt wire frames leave the socket poisoned while reporting `is_connected=True` / `last_error=None` and bypassing reconnect backoff.

**Action Required:** Route **Signal S1** (and bundled minor hardening **Signal S2**) to **`KSL-01 Stage 1`** for a Local Remap + remap receipt → `KSL-01 Stage 2` implementation + regression tests → fresh `KSL-01 Stage 3` re-audit.
