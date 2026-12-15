"""Thread-safe OpenRGB SDK TCP client with graceful offline/reconnect backoff and LED probe helpers."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from enum import Enum
import math
import select
import socket
import threading
import time

from openrgb_ring_synth.models import BLACK, WHITE, RgbColor
from openrgb_ring_synth.sdk.protocol import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    HEADER_SIZE,
    MAX_SUPPORTED_PROTOCOL_VERSION,
    ControllerData,
    ModeData,
    OpenRGBError,
    OpenRGBProtocolError,
    PacketHeader,
    PacketId,
    decode_controller_count,
    decode_controller_data,
    decode_protocol_version,
    encode_client_name,
    encode_controller_data_request,
    encode_protocol_version,
    encode_resize_zone_payload,
    encode_update_leds_payload,
    encode_update_mode_payload,
    encode_update_single_led_payload,
    encode_update_zone_leds_payload,
    pack_packet,
    unpack_header,
)

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _require_int(
    value: object,
    name: str,
    *,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an int, got {type(value).__name__}")
    if min_value is not None and value < min_value:
        raise ValueError(f"{name} must be >= {min_value}, got {value}")
    if max_value is not None and value > max_value:
        raise ValueError(f"{name} must be <= {max_value}, got {value}")
    return value


def _require_float(
    value: object,
    name: str,
    *,
    min_value: float | None = None,
    exclusive_min: float | None = None,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number, got {type(value).__name__}")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite, got {value!r}")
    if exclusive_min is not None and result <= exclusive_min:
        raise ValueError(f"{name} must be > {exclusive_min}, got {result}")
    if min_value is not None and result < min_value:
        raise ValueError(f"{name} must be >= {min_value}, got {result}")
    return result


def _require_bool(value: object, name: str) -> bool:
    if not isinstance(value, bool):
        raise TypeError(f"{name} must be a bool, got {type(value).__name__}")
    return value


class OpenRGBConnectionError(OpenRGBError):
    """Raised when an OpenRGB SDK query requires a live socket that is offline or dropped."""


class ConnectionState(str, Enum):
    """Observable transport lifecycle state for status telemetry."""

    OFFLINE = "offline"
    CONNECTED = "connected"
    RECONNECTING = "reconnecting"


class OpenRGBClient:
    """Binary TCP client for OpenRGB's SDK Server (`127.0.0.1:6742`).

    Communicates exclusively through OpenRGB's SDK Server in `Direct` mode and
    degrades cleanly when the SDK Server is offline or restarts.
    """

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        *,
        client_name: str = "openrgb-ring-synth",
        max_protocol_version: int = MAX_SUPPORTED_PROTOCOL_VERSION,
        connect_timeout: float = 1.0,
        io_timeout: float = 1.5,
        negotiation_timeout: float = 0.35,
        reconnect_initial_delay: float = 0.5,
        reconnect_max_delay: float = 10.0,
        reconnect_backoff_factor: float = 2.0,
        clock: Callable[[], float] = time.monotonic,
        allow_remote: bool = False,
    ) -> None:
        if not isinstance(host, str):
            raise TypeError(f"host must be a str, got {type(host).__name__}")
        _require_bool(allow_remote, "allow_remote")
        if not allow_remote and host not in LOOPBACK_HOSTS:
            raise ValueError(
                f"OpenRGBClient enforces localhost-only connections (got {host!r}); "
                "use 127.0.0.1 per hardware safety boundary"
            )
        if not isinstance(client_name, str):
            raise TypeError(f"client_name must be a str, got {type(client_name).__name__}")
        port = _require_int(port, "port", min_value=1, max_value=65535)
        max_protocol_version = _require_int(
            max_protocol_version,
            "max_protocol_version",
            min_value=0,
            max_value=MAX_SUPPORTED_PROTOCOL_VERSION,
        )
        connect_timeout = _require_float(connect_timeout, "connect_timeout", exclusive_min=0.0)
        io_timeout = _require_float(io_timeout, "io_timeout", exclusive_min=0.0)
        negotiation_timeout = _require_float(negotiation_timeout, "negotiation_timeout", exclusive_min=0.0)
        reconnect_initial_delay = _require_float(
            reconnect_initial_delay, "reconnect_initial_delay", min_value=0.0
        )
        reconnect_max_delay = _require_float(
            reconnect_max_delay, "reconnect_max_delay", min_value=reconnect_initial_delay
        )
        reconnect_backoff_factor = _require_float(
            reconnect_backoff_factor, "reconnect_backoff_factor", min_value=1.0
        )

        self.host = host
        self.port = port
        self.client_name = client_name
        self.max_protocol_version = max_protocol_version
        self.connect_timeout = connect_timeout
        self.io_timeout = io_timeout
        self.negotiation_timeout = negotiation_timeout
        self.reconnect_initial_delay = reconnect_initial_delay
        self.reconnect_max_delay = reconnect_max_delay
        self.reconnect_backoff_factor = reconnect_backoff_factor
        self._clock = clock

        self._lock = threading.RLock()
        self._sock: socket.socket | None = None
        self._state: ConnectionState = ConnectionState.OFFLINE
        self._protocol_version: int = 0
        self._last_error: str | None = None
        self._controllers: list[ControllerData] = []
        self._direct_mode_ready: set[int] = set()
        self._device_list_updates: int = 0

        self._reconnect_failures: int = 0
        self._next_reconnect_at: float = 0.0

    # Status properties are lock-free snapshot reads (single attribute loads are atomic).
    # They must never wait on `_lock`, which is held across socket I/O: a slow OpenRGB reply
    # would otherwise stall every caller that only wants to *display* connection status.

    @property
    def is_connected(self) -> bool:
        return self._sock is not None and self._state == ConnectionState.CONNECTED

    @property
    def connection_state(self) -> ConnectionState:
        return self._state

    @property
    def protocol_version(self) -> int:
        return self._protocol_version

    @property
    def last_error(self) -> str | None:
        return self._last_error

    @property
    def controllers(self) -> tuple[ControllerData, ...]:
        return tuple(self._controllers)

    @property
    def device_list_updates(self) -> int:
        return self._device_list_updates

    @property
    def next_reconnect_at(self) -> float:
        return self._next_reconnect_at

    def __enter__(self) -> OpenRGBClient:
        self.connect()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.disconnect()

    def connect(self) -> bool:
        """Attempt to connect, negotiate SDK protocol version, and register client name.

        Returns `True` on success; on connection failure records `last_error`,
        schedules exponential reconnect backoff, and returns `False`.
        """
        with self._lock:
            if self._sock is not None:
                prev_failures = self._reconnect_failures
                if self._check_peer_alive_locked():
                    return True
                # Dead socket was closed by _check_peer_alive_locked(); keep a single
                # backoff step if this explicit reconnect attempt also fails.
                self._reconnect_failures = prev_failures
            self._state = ConnectionState.RECONNECTING
            sock: socket.socket | None = None
            try:
                sock = socket.create_connection((self.host, self.port), timeout=self.connect_timeout)
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                sock.settimeout(self.io_timeout)
                self._sock = sock

                self._protocol_version = self._negotiate_protocol_version()
                self._send_raw(
                    pack_packet(
                        0,
                        PacketId.SET_CLIENT_NAME,
                        encode_client_name(self.client_name),
                    )
                )

                self._state = ConnectionState.CONNECTED
                self._last_error = None
                self._reconnect_failures = 0
                self._next_reconnect_at = 0.0
                self._direct_mode_ready.clear()
                return True
            except (OSError, OpenRGBError) as exc:
                self._close_socket_locked()
                self._record_failure_locked(str(exc))
                return False

    def disconnect(self) -> None:
        """Close the active socket cleanly and reset connection state to offline."""
        with self._lock:
            self._close_socket_locked()
            self._state = ConnectionState.OFFLINE
            self._protocol_version = 0
            self._direct_mode_ready.clear()
            self._reconnect_failures = 0
            self._next_reconnect_at = 0.0

    def ensure_connected(self, *, force: bool = False) -> bool:
        """Return `True` if connected, or attempt reconnect when backoff has elapsed."""
        _require_bool(force, "force")
        with self._lock:
            if self._sock is not None:
                if self._check_peer_alive_locked():
                    return True
                # Peer dropped; fall through to backoff check.
            now = self._clock()
            if not force and now < self._next_reconnect_at:
                return False
            return self.connect()

    def _close_socket_locked(self) -> None:
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def _record_failure_locked(self, message: str) -> None:
        self._state = ConnectionState.OFFLINE
        self._last_error = message
        self._direct_mode_ready.clear()
        delay = min(
            self.reconnect_max_delay,
            self.reconnect_initial_delay * (self.reconnect_backoff_factor ** self._reconnect_failures),
        )
        self._reconnect_failures += 1
        self._next_reconnect_at = self._clock() + delay

    def _handle_drop_locked(self, exc: Exception) -> None:
        self._close_socket_locked()
        self._record_failure_locked(str(exc))

    def _negotiate_protocol_version(self) -> int:
        if self.max_protocol_version == 0:
            return 0
        assert self._sock is not None
        prev_timeout = self._sock.gettimeout()
        self._sock.settimeout(self.negotiation_timeout)
        try:
            self._send_raw(
                pack_packet(
                    0,
                    PacketId.REQUEST_PROTOCOL_VERSION,
                    encode_protocol_version(self.max_protocol_version),
                )
            )
            _header, payload = self._recv_packet_for_locked(PacketId.REQUEST_PROTOCOL_VERSION)
            server_version = decode_protocol_version(payload)
            return min(self.max_protocol_version, server_version)
        except TimeoutError:
            # Legacy protocol v0 OpenRGB servers do not reply to packet ID 40.
            return 0
        finally:
            if self._sock is not None:
                self._sock.settimeout(prev_timeout)

    def _check_peer_alive_locked(self) -> bool:
        """Non-blocking probe for peer EOF or unsolicited notifications before a push."""
        sock = self._sock
        if sock is None:
            return False
        while True:
            try:
                readable, _, _ = select.select([sock], [], [], 0.0)
            except (OSError, ValueError) as exc:
                self._handle_drop_locked(exc)
                return False
            if not readable:
                return True
            try:
                peek = sock.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT)
            except BlockingIOError:
                return True
            except OSError as exc:
                self._handle_drop_locked(exc)
                return False
            if peek == b"":
                self._handle_drop_locked(OpenRGBConnectionError("OpenRGB SDK server closed connection"))
                return False
            # Drain unsolicited server packet (e.g. DEVICE_LIST_UPDATED).
            try:
                header, _payload = self._recv_one_packet_locked()
            except (OSError, OpenRGBError) as exc:
                self._handle_drop_locked(exc)
                return False
            if header.packet_id == PacketId.DEVICE_LIST_UPDATED:
                self._device_list_updates += 1

    def _send_raw(self, data: bytes) -> None:
        if self._sock is None:
            raise OpenRGBConnectionError("OpenRGBClient is offline")
        self._sock.sendall(data)

    def _recv_exact_locked(self, length: int) -> bytes:
        if self._sock is None:
            raise OpenRGBConnectionError("OpenRGBClient is offline")
        if length == 0:
            return b""
        chunks: list[bytes] = []
        remaining = length
        while remaining > 0:
            chunk = self._sock.recv(remaining)
            if not chunk:
                raise OpenRGBConnectionError("OpenRGB SDK server closed connection mid-packet")
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def _recv_one_packet_locked(self) -> tuple[PacketHeader, bytes]:
        raw_header = self._recv_exact_locked(HEADER_SIZE)
        header = unpack_header(raw_header)
        payload = self._recv_exact_locked(header.data_size)
        return header, payload

    def _recv_packet_for_locked(
        self,
        expected_packet_id: PacketId,
        *,
        expected_device_idx: int | None = None,
    ) -> tuple[PacketHeader, bytes]:
        while True:
            header, payload = self._recv_one_packet_locked()
            if header.packet_id == PacketId.DEVICE_LIST_UPDATED and expected_packet_id != PacketId.DEVICE_LIST_UPDATED:
                self._device_list_updates += 1
                continue
            if header.packet_id != expected_packet_id:
                raise OpenRGBProtocolError(
                    f"Unexpected OpenRGB reply packet_id {header.packet_id}; expected {int(expected_packet_id)}"
                )
            if expected_device_idx is not None and header.device_idx != expected_device_idx:
                raise OpenRGBProtocolError(
                    f"Unexpected OpenRGB reply device_idx {header.device_idx}; expected {expected_device_idx}"
                )
            return header, payload

    def get_controller_count(self) -> int:
        """Query the number of controllers exposed by the OpenRGB SDK Server."""
        packet = pack_packet(0, PacketId.REQUEST_CONTROLLER_COUNT)
        with self._lock:
            if not self.is_connected:
                raise OpenRGBConnectionError("Cannot query controller count while offline")
            try:
                self._send_raw(packet)
                _header, payload = self._recv_packet_for_locked(PacketId.REQUEST_CONTROLLER_COUNT)
                return decode_controller_count(payload)
            except OpenRGBProtocolError as exc:
                self._handle_drop_locked(exc)
                raise
            except (OSError, OpenRGBConnectionError) as exc:
                self._handle_drop_locked(exc)
                raise OpenRGBConnectionError(f"Failed to query controller count: {exc}") from exc

    def get_controller_data(self, device_idx: int) -> ControllerData:
        """Query and parse the `ControllerData` descriptor for `device_idx`."""
        device_idx = _require_int(device_idx, "device_idx", min_value=0)
        with self._lock:
            if not self.is_connected:
                raise OpenRGBConnectionError("Cannot query controller data while offline")
            req_payload = encode_controller_data_request(self._protocol_version)
            packet = pack_packet(device_idx, PacketId.REQUEST_CONTROLLER_DATA, req_payload)
            try:
                self._send_raw(packet)
                _header, payload = self._recv_packet_for_locked(
                    PacketId.REQUEST_CONTROLLER_DATA,
                    expected_device_idx=device_idx,
                )
                return decode_controller_data(payload, index=device_idx, protocol_version=self._protocol_version)
            except OpenRGBProtocolError as exc:
                self._handle_drop_locked(exc)
                raise
            except (OSError, OpenRGBConnectionError) as exc:
                self._handle_drop_locked(exc)
                raise OpenRGBConnectionError(
                    f"Failed to query controller {device_idx}: {exc}"
                ) from exc

    def get_controllers(self) -> list[ControllerData]:
        """Enumerate all connected controllers and update the cached controller list."""
        with self._lock:
            count = self.get_controller_count()
            devices = [self.get_controller_data(idx) for idx in range(count)]
            self._controllers = devices
            return list(devices)

    def find_controller(
        self,
        name_query: str,
        *,
        refresh: bool = False,
    ) -> ControllerData | None:
        """Find a controller by exact case-insensitive match, falling back to substring match."""
        with self._lock:
            if refresh or (not self._controllers and self.is_connected):
                self.get_controllers()
            needle = name_query.strip().lower()
            for ctrl in self._controllers:
                if ctrl.name.strip().lower() == needle:
                    return ctrl
            for ctrl in self._controllers:
                if needle in ctrl.name.lower():
                    return ctrl
            return None

    def set_custom_mode(self, device_idx: int) -> None:
        """Send `RGBCONTROLLER_SETCUSTOMMODE` (1100) to `device_idx`."""
        device_idx = _require_int(device_idx, "device_idx", min_value=0)
        packet = pack_packet(device_idx, PacketId.RGBCONTROLLER_SETCUSTOMMODE)
        with self._lock:
            if not self.is_connected:
                raise OpenRGBConnectionError("Cannot set custom mode while offline")
            try:
                self._send_raw(packet)
            except (OSError, OpenRGBConnectionError) as exc:
                self._handle_drop_locked(exc)
                raise OpenRGBConnectionError(f"Failed to set custom mode: {exc}") from exc

    def update_mode(self, device_idx: int, mode_idx: int, mode: ModeData) -> None:
        """Send `RGBCONTROLLER_UPDATEMODE` (1101) to switch or configure a device mode."""
        device_idx = _require_int(device_idx, "device_idx", min_value=0)
        mode_idx = _require_int(mode_idx, "mode_idx", min_value=0)
        with self._lock:
            if not self.is_connected:
                raise OpenRGBConnectionError("Cannot update mode while offline")
            payload = encode_update_mode_payload(mode_idx, mode, self._protocol_version)
            packet = pack_packet(device_idx, PacketId.RGBCONTROLLER_UPDATEMODE, payload)
            try:
                self._send_raw(packet)
            except (OSError, OpenRGBConnectionError) as exc:
                self._handle_drop_locked(exc)
                raise OpenRGBConnectionError(f"Failed to update mode: {exc}") from exc

    def select_direct_mode(
        self,
        device_idx: int,
        controller: ControllerData | None = None,
        *,
        force: bool = False,
    ) -> int:
        """Ensure `device_idx` is in `Direct` mode (via `UPDATEMODE` or `SETCUSTOMMODE` fallback).

        Returns the selected Direct mode index, or `-1` when falling back to `SetCustomMode`.
        """
        device_idx = _require_int(device_idx, "device_idx", min_value=0)
        _require_bool(force, "force")
        with self._lock:
            ctrl = controller if controller is not None else self.get_controller_data(device_idx)
            direct_idx = ctrl.find_mode_index("Direct")
            if direct_idx is not None:
                if force or ctrl.active_mode != direct_idx:
                    self.update_mode(device_idx, direct_idx, ctrl.modes[direct_idx])
                self._direct_mode_ready.add(device_idx)
                return direct_idx
            self.set_custom_mode(device_idx)
            self._direct_mode_ready.add(device_idx)
            return -1

    def _send_push_packet(self, packet: bytes) -> bool:
        with self._lock:
            if not self.ensure_connected():
                return False
            try:
                self._send_raw(packet)
                return True
            except (OSError, OpenRGBError) as exc:
                self._handle_drop_locked(exc)
                return False

    def update_leds(self, device_idx: int, colors: Sequence[RgbColor]) -> bool:
        """Update all LEDs on `device_idx` (`RGBCONTROLLER_UPDATELEDS`, 1050)."""
        device_idx = _require_int(device_idx, "device_idx", min_value=0)
        payload = encode_update_leds_payload(colors)
        return self._send_push_packet(pack_packet(device_idx, PacketId.RGBCONTROLLER_UPDATELEDS, payload))

    def update_zone_leds(self, device_idx: int, zone_idx: int, colors: Sequence[RgbColor]) -> bool:
        """Update LEDs for `zone_idx` on `device_idx` (`RGBCONTROLLER_UPDATEZONELEDS`, 1051)."""
        device_idx = _require_int(device_idx, "device_idx", min_value=0)
        zone_idx = _require_int(zone_idx, "zone_idx", min_value=0)
        payload = encode_update_zone_leds_payload(zone_idx, colors)
        return self._send_push_packet(
            pack_packet(device_idx, PacketId.RGBCONTROLLER_UPDATEZONELEDS, payload)
        )

    def update_single_led(self, device_idx: int, led_idx: int, color: RgbColor) -> bool:
        """Update a single LED on `device_idx` (`RGBCONTROLLER_UPDATESINGLELED`, 1052)."""
        device_idx = _require_int(device_idx, "device_idx", min_value=0)
        led_idx = _require_int(led_idx, "led_idx", min_value=0)
        payload = encode_update_single_led_payload(led_idx, color)
        return self._send_push_packet(
            pack_packet(device_idx, PacketId.RGBCONTROLLER_UPDATESINGLELED, payload)
        )

    def resize_zone(self, device_idx: int, zone_idx: int, new_size: int) -> bool:
        """Resize a resizable zone on `device_idx` (`RGBCONTROLLER_RESIZEZONE`, 1000)."""
        device_idx = _require_int(device_idx, "device_idx", min_value=0)
        zone_idx = _require_int(zone_idx, "zone_idx", min_value=0)
        new_size = _require_int(new_size, "new_size", min_value=0)
        payload = encode_resize_zone_payload(zone_idx, new_size)
        return self._send_push_packet(pack_packet(device_idx, PacketId.RGBCONTROLLER_RESIZEZONE, payload))

    def push_zone_frame(
        self,
        device_idx: int,
        zone_idx: int,
        colors: Sequence[RgbColor],
        *,
        ensure_direct: bool = True,
    ) -> bool:
        """Push a full zone color frame, auto-selecting Direct mode once per connection."""
        device_idx = _require_int(device_idx, "device_idx", min_value=0)
        zone_idx = _require_int(zone_idx, "zone_idx", min_value=0)
        _require_bool(ensure_direct, "ensure_direct")
        payload = encode_update_zone_leds_payload(zone_idx, colors)
        packet = pack_packet(device_idx, PacketId.RGBCONTROLLER_UPDATEZONELEDS, payload)
        with self._lock:
            if not self.ensure_connected():
                return False
            if ensure_direct and device_idx not in self._direct_mode_ready:
                try:
                    self.select_direct_mode(device_idx)
                except (OSError, OpenRGBError) as exc:
                    if self._sock is not None or self._state == ConnectionState.CONNECTED:
                        self._handle_drop_locked(exc)
                    return False
            return self._send_push_packet(packet)

    # ------------------------------------------------------------------
    # LED Mapper Probe Helpers (Interactive Ring Index Discovery)
    # ------------------------------------------------------------------

    def highlight_indices(
        self,
        device_idx: int,
        zone_idx: int,
        total_leds: int,
        indices: Iterable[int],
        color: RgbColor = WHITE,
        background: RgbColor = BLACK,
        *,
        ensure_direct: bool = True,
    ) -> bool:
        """Light an exact set of LED indices inside `zone_idx` while setting all others to `background`."""
        device_idx = _require_int(device_idx, "device_idx", min_value=0)
        zone_idx = _require_int(zone_idx, "zone_idx", min_value=0)
        total_leds = _require_int(total_leds, "total_leds", min_value=1)
        _require_bool(ensure_direct, "ensure_direct")
        buffer = [background] * total_leds
        for idx in indices:
            if isinstance(idx, bool) or not isinstance(idx, int):
                raise TypeError(f"LED index must be int, got {type(idx).__name__}")
            if not (0 <= idx < total_leds):
                raise IndexError(f"LED index {idx} out of range for total_leds={total_leds}")
            buffer[idx] = color
        return self.push_zone_frame(device_idx, zone_idx, buffer, ensure_direct=ensure_direct)

    def highlight_single_led(
        self,
        device_idx: int,
        zone_idx: int,
        total_leds: int,
        led_idx: int,
        color: RgbColor = WHITE,
        background: RgbColor = BLACK,
        *,
        ensure_direct: bool = True,
    ) -> bool:
        """Light a single LED `led_idx` inside `zone_idx` and blank all other LEDs."""
        return self.highlight_indices(
            device_idx,
            zone_idx,
            total_leds,
            (led_idx,),
            color=color,
            background=background,
            ensure_direct=ensure_direct,
        )

    def highlight_range(
        self,
        device_idx: int,
        zone_idx: int,
        total_leds: int,
        start_idx: int,
        end_idx: int,
        color: RgbColor = RgbColor(0, 212, 255),
        background: RgbColor = BLACK,
        *,
        inclusive: bool = True,
        ensure_direct: bool = True,
    ) -> bool:
        """Light a contiguous range of LEDs inside `zone_idx` for ring/fan boundary probing."""
        device_idx = _require_int(device_idx, "device_idx", min_value=0)
        zone_idx = _require_int(zone_idx, "zone_idx", min_value=0)
        total_leds = _require_int(total_leds, "total_leds", min_value=1)
        start_idx = _require_int(start_idx, "start_idx")
        end_idx = _require_int(end_idx, "end_idx")
        _require_bool(inclusive, "inclusive")
        _require_bool(ensure_direct, "ensure_direct")
        stop = end_idx + 1 if inclusive else end_idx
        if start_idx < 0 or stop < start_idx or stop > total_leds:
            raise ValueError(
                f"Invalid range [{start_idx}, {end_idx}] (inclusive={inclusive}) for total_leds={total_leds}"
            )
        return self.highlight_indices(
            device_idx,
            zone_idx,
            total_leds,
            range(start_idx, stop),
            color=color,
            background=background,
            ensure_direct=ensure_direct,
        )

    def blackout(
        self,
        device_idx: int,
        zone_idx: int,
        total_leds: int,
        *,
        ensure_direct: bool = False,
    ) -> bool:
        """Turn off all LEDs in `zone_idx` (`#000000`)."""
        device_idx = _require_int(device_idx, "device_idx", min_value=0)
        zone_idx = _require_int(zone_idx, "zone_idx", min_value=0)
        total_leds = _require_int(total_leds, "total_leds", min_value=1)
        _require_bool(ensure_direct, "ensure_direct")
        return self.push_zone_frame(
            device_idx,
            zone_idx,
            [BLACK] * total_leds,
            ensure_direct=ensure_direct,
        )
