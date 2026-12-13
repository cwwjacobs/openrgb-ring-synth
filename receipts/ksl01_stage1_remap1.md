# KSL-01 Stage 1 — Local Remap #1 Receipt

- **KSL ID:** `KSL-01` — Core Infra, Shared Contracts, Topology & OpenRGB SDK Transport
- **Date:** 2026-12-13
- **Role:** Field Agent Builder (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6 (Failure Ladder Step 2 — Local Remap)
- **Triggering Audit Receipt:** `receipts/ksl01_stage3_audit.md` (Verdict: FAIL on Signal S1, bundled with Signal S2)
- **Preserved Receipts:** `receipts/ksl01_stage1_map.md`, `receipts/ksl01_stage2_build.md`, `receipts/ksl01_stage3_audit.md` (all retained untouched)

---

## 1. Daily Contract Acceptance (2026-12-13)

I explicitly reaffirm acceptance of **`contracts/builder_invariants.md`** for **2026-12-13**, together with the Ultra Kernel in `UKSLMap.md`, `Standards.md`, and Terminus Protocol U-KSL Core Canon v0.6.

---

## 2. What Failed (From `receipts/ksl01_stage3_audit.md`)

1. **Signal S1 (Blocking — Transport Wire-Protocol Error State Machine):**
   - `OpenRGBClient.get_controller_count()` and `OpenRGBClient.get_controller_data()` caught only `(OSError, OpenRGBConnectionError)` around the post-send wire receive/decode path, omitting wire-sourced `OpenRGBProtocolError` (e.g., corrupt magic `b"JUNK"` or truncated `ControllerData`). When a peer sent corrupt frames, the poisoned TCP socket remained open with `is_connected=True`, `connection_state=CONNECTED`, `last_error=None`, and `next_reconnect_at=0.0`.
   - `OpenRGBClient.push_zone_frame(..., ensure_direct=True)` caught `(OSError, OpenRGBError)` around `select_direct_mode()` and returned `False` without ensuring the broken socket was closed or reconnect backoff armed, allowing repeated unthrottled requests onto a poisoned socket.
2. **Signal S2 (Bundled Minor Validation & Dead-Socket Hardening):**
   - `OpenRGBClient.__init__` accepted `bool` for integer parameters (`port`, `max_protocol_version`), non-finite floats (`NaN` / `Inf`), and non-positive timeouts (`connect_timeout <= 0`, `io_timeout <= 0`, `negotiation_timeout <= 0`).
   - Public methods (`get_controller_data`, `set_custom_mode`, `update_mode`, `select_direct_mode`, `update_leds`, `update_zone_leds`, `update_single_led`, `resize_zone`, `push_zone_frame`, `highlight_indices`, `highlight_single_led`, `highlight_range`, `blackout`) did not consistently reject `bool` for integer arguments (`device_idx`, `zone_idx`, `led_idx`, `total_leds`, `start_idx`, `end_idx`, `new_size`, `mode_idx`).
   - `OpenRGBClient.connect()` returned `True` immediately when `self._sock is not None` without checking `_check_peer_alive_locked()`, unlike `ensure_connected()`.

---

## 3. Why This Remap Stays Strictly Inside `UKSLMap.md`

- Does **not** alter KSL-01's required outputs, handoff contracts, acceptance checks, the Ultra Kernel, or the Intra KSL set.
- Hardens `src/openrgb_ring_synth/sdk/client.py` and expands deterministic real-socket regression coverage in `tests/test_sdk_client.py` — both already authorized inside `receipts/ksl01_stage1_map.md` §3.
- Preserves all valid work in `models.py`, `topology/`, `sdk/protocol.py`, `sdk/mock_server.py`, and all existing tests and receipts untouched.

---

## 4. Exact Mapped Code & Test Changes

### File 1: `src/openrgb_ring_synth/sdk/client.py`
1. Add strict private validation helpers matching `models.py` / `topology/geometry.py` discipline:
   - `_require_int(value, name, *, min_value=None, max_value=None)` (rejects `bool` and non-`int` with `TypeError`; enforces bounds with `ValueError`).
   - `_require_float(value, name, *, min_value=None, exclusive_min=None)` (rejects `bool` and non-numbers with `TypeError`; rejects `NaN`/`Inf` and out-of-range values with `ValueError`).
   - `_require_bool(value, name)` (rejects non-`bool` with `TypeError`).
2. Harden `OpenRGBClient.__init__`:
   - Validate `host` (`str`), `allow_remote` (`bool`), `client_name` (`str`), `port` (`int` `1..65535`, no `bool`), `max_protocol_version` (`int` `0..4`, no `bool`), `connect_timeout` / `io_timeout` / `negotiation_timeout` (finite `> 0.0`), `reconnect_initial_delay` (finite `>= 0.0`), `reconnect_max_delay` (finite `>= reconnect_initial_delay`), `reconnect_backoff_factor` (finite `>= 1.0`).
3. Harden `connect()`:
   - When `self._sock is not None`, call `self._check_peer_alive_locked()`; return `True` only if the peer socket is still alive. If the dead socket was closed, preserve the prior failure counter (`prev_failures`) before immediately attempting a fresh connection so a single failed reconnect counts as one backoff step and a live restarted server recovers immediately.
4. Fix Signal S1 across wire-response & frame-push paths while keeping pre-send caller argument validation non-destructive:
   - Validate caller arguments and pack request bytes *before* socket I/O in `get_controller_count()`, `get_controller_data()`, `set_custom_mode()`, `update_mode()`, `select_direct_mode()`, `update_leds()`, `update_zone_leds()`, `update_single_led()`, `resize_zone()`, `push_zone_frame()`, `highlight_indices()`, `highlight_range()`, and `blackout()`.
   - In `get_controller_count()` and `get_controller_data()`, catch wire-phase `OpenRGBProtocolError`, call `self._handle_drop_locked(exc)` (closing the poisoned socket, setting `ConnectionState.OFFLINE`, recording `last_error`, arming reconnect backoff), and re-raise `OpenRGBProtocolError`.
   - In `push_zone_frame(..., ensure_direct=True)`, when catching `(OSError, OpenRGBError)` from `select_direct_mode()`, guarantee the connection is dropped and backoff armed if the socket or state is still open/connected (`if self._sock is not None or self._state == ConnectionState.CONNECTED: self._handle_drop_locked(exc)`), then return `False`.

### File 2: `tests/test_sdk_client.py`
Add deterministic real-socket regression tests covering:
1. Corrupt header magic (`b"JUNK"`) during `get_controller_count()` → raises `OpenRGBProtocolError`, closes socket, sets `OFFLINE`, populates `last_error`, arms backoff, and cleanly recovers when healthy server is reached after backoff.
2. Truncated `ControllerData` payload during `get_controller_data()` → raises `OpenRGBProtocolError`, drops poisoned socket, sets `OFFLINE`, populates `last_error`, arms backoff.
3. Corrupt wire frame during `push_zone_frame(..., ensure_direct=True)` → drops poisoned socket on frame 1, sets `OFFLINE` + `last_error` + backoff, throttles subsequent frames during backoff window (zero extra wire hits), and recovers cleanly once a healthy server is listening and backoff elapses.
4. Pre-send invalid argument errors (`get_controller_data(-1)`, `get_controller_data(True)`) stay non-destructive to a healthy open socket.
5. `OpenRGBClient.__init__` and LED/probe methods reject `bool`, `NaN`, `Inf`, and non-positive timeouts cleanly.
6. `connect()` detects a dead peer socket via `_check_peer_alive_locked()`, recovers cleanly when server is listening, and fails with single-step backoff when server is offline.

---

## 5. Planned Verification & Stage 2 Remap Receipt

- Run fresh `cd /home/operator/Desktop/OpenRGBfanLED && .venv/bin/python -m pytest -v`.
- Record exact command, full fresh output, and file diff summary in `receipts/ksl01_stage2_remap1_build.md`.
- Hand off to Stage 3 Auditor for re-audit.
