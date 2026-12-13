"""Pure-stdlib RFC 6455 WebSocket framing, handshake, and telemetry broadcast hub."""

from __future__ import annotations

import base64
from collections.abc import Callable, Mapping
import hashlib
import json
import select
import socket
import struct
import threading
import time
from typing import Any, Final

WS_MAGIC_GUID: Final[str] = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

OPCODE_CONTINUATION: Final[int] = 0x0
OPCODE_TEXT: Final[int] = 0x1
OPCODE_BINARY: Final[int] = 0x2
OPCODE_CLOSE: Final[int] = 0x8
OPCODE_PING: Final[int] = 0x9
OPCODE_PONG: Final[int] = 0xA

DEFAULT_MAX_PAYLOAD_BYTES: Final[int] = 256 * 1024


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Non-standard JSON constant {token!r} is not allowed (RFC 8259)")


class WebSocketError(Exception):
    """Base exception for RFC 6455 WebSocket handshake or framing failures."""


class WebSocketHandshakeError(WebSocketError):
    """Raised when an HTTP Upgrade request fails RFC 6455 validation."""


class WebSocketProtocolError(WebSocketError):
    """Raised when an incoming WebSocket frame violates RFC 6455."""

    def __init__(self, message: str, close_code: int = 1002) -> None:
        super().__init__(message)
        self.close_code = close_code


def compute_accept_key(sec_websocket_key: str) -> str:
    """Compute the RFC 6455 Section 1.3 `Sec-WebSocket-Accept` header value."""
    if not isinstance(sec_websocket_key, str) or not sec_websocket_key.strip():
        raise WebSocketHandshakeError("Missing or empty Sec-WebSocket-Key header")
    digest = hashlib.sha1((sec_websocket_key.strip() + WS_MAGIC_GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


def validate_upgrade_headers(headers: Mapping[str, str]) -> str:
    """Validate RFC 6455 WebSocket upgrade request headers and return `Sec-WebSocket-Accept`."""
    lowered = {k.lower(): v for k, v in headers.items()}
    upgrade = lowered.get("upgrade", "").strip().lower()
    if upgrade != "websocket":
        raise WebSocketHandshakeError(f"Expected Upgrade: websocket, got {upgrade!r}")

    connection_tokens = {
        tok.strip().lower()
        for tok in lowered.get("connection", "").split(",")
        if tok.strip()
    }
    if "upgrade" not in connection_tokens:
        raise WebSocketHandshakeError("Missing Connection: Upgrade token")

    version = lowered.get("sec-websocket-version", "").strip()
    if version != "13":
        raise WebSocketHandshakeError(f"Unsupported Sec-WebSocket-Version {version!r}; expected '13'")

    key = lowered.get("sec-websocket-key", "").strip()
    if not key:
        raise WebSocketHandshakeError("Missing Sec-WebSocket-Key header")
    try:
        decoded_key = base64.b64decode(key, validate=True)
    except Exception as exc:
        raise WebSocketHandshakeError("Invalid base64 Sec-WebSocket-Key header") from exc
    if len(decoded_key) != 16:
        raise WebSocketHandshakeError(
            f"Sec-WebSocket-Key must decode to 16 bytes, got {len(decoded_key)}"
        )

    return compute_accept_key(key)


def build_handshake_response(accept_key: str) -> bytes:
    """Build an HTTP/1.1 101 Switching Protocols response for a WebSocket upgrade."""
    lines = (
        "HTTP/1.1 101 Switching Protocols",
        "Upgrade: websocket",
        "Connection: Upgrade",
        f"Sec-WebSocket-Accept: {accept_key}",
        "",
        "",
    )
    return "\r\n".join(lines).encode("ascii")


def _apply_mask(payload: bytes, mask_key: bytes) -> bytes:
    return bytes(b ^ mask_key[idx & 3] for idx, b in enumerate(payload))


def encode_frame(
    opcode: int,
    payload: bytes = b"",
    *,
    fin: bool = True,
    mask_key: bytes | None = None,
) -> bytes:
    """Encode an RFC 6455 WebSocket frame (unmasked by default for server->client)."""
    if not (0 <= opcode <= 0xF):
        raise ValueError(f"Invalid WebSocket opcode {opcode!r}")
    if mask_key is not None and len(mask_key) != 4:
        raise ValueError(f"WebSocket mask_key must be exactly 4 bytes, got {len(mask_key)}")

    first_byte = (0x80 if fin else 0x00) | (opcode & 0x0F)
    length = len(payload)
    mask_bit = 0x80 if mask_key is not None else 0x00

    if length < 126:
        header = struct.pack("!BB", first_byte, mask_bit | length)
    elif length <= 0xFFFF:
        header = struct.pack("!BBH", first_byte, mask_bit | 126, length)
    else:
        header = struct.pack("!BBQ", first_byte, mask_bit | 127, length)

    if mask_key is not None:
        return header + mask_key + _apply_mask(payload, mask_key)
    return header + payload


def encode_close_payload(code: int = 1000, reason: str = "") -> bytes:
    reason_bytes = reason.encode("utf-8")[:123]
    return struct.pack("!H", code) + reason_bytes


class WebSocketConnection:
    """Thread-safe RFC 6455 server-side WebSocket connection."""

    def __init__(
        self,
        sock: socket.socket,
        *,
        max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES,
    ) -> None:
        self._sock = sock
        self._max_payload_bytes = max_payload_bytes
        self._send_lock = threading.Lock()
        self._closed = False
        try:
            self._sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass

    @property
    def is_closed(self) -> bool:
        return self._closed

    def _send_raw(self, data: bytes) -> bool:
        with self._send_lock:
            if self._closed:
                return False
            try:
                self._sock.sendall(data)
                return True
            except OSError:
                self._closed = True
                return False

    def send_text(self, text: str) -> bool:
        return self._send_raw(encode_frame(OPCODE_TEXT, text.encode("utf-8")))

    def send_json(self, payload: Any) -> bool:
        return self.send_text(json.dumps(payload, separators=(",", ":"), allow_nan=False))

    def send_pong(self, payload: bytes = b"") -> bool:
        return self._send_raw(encode_frame(OPCODE_PONG, payload[:125]))

    def close(self, code: int = 1000, reason: str = "") -> None:
        with self._send_lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._sock.sendall(encode_frame(OPCODE_CLOSE, encode_close_payload(code, reason)))
            except OSError:
                pass
            try:
                self._sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self._sock.close()
            except OSError:
                pass

    def _recv_exact(
        self,
        length: int,
        stop_event: threading.Event | None = None,
        poll_interval_s: float = 0.05,
    ) -> bytes | None:
        if length == 0:
            return b""
        chunks: list[bytes] = []
        remaining = length
        while remaining > 0:
            if self._closed or (stop_event is not None and stop_event.is_set()):
                return None
            try:
                ready, _, _ = select.select([self._sock], [], [], poll_interval_s)
            except (OSError, ValueError):
                return None
            if not ready:
                continue
            try:
                chunk = self._sock.recv(remaining)
            except TimeoutError:
                continue
            except OSError:
                return None
            if not chunk:
                return None
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def recv_frame(
        self,
        *,
        stop_event: threading.Event | None = None,
        require_masked: bool = True,
    ) -> tuple[bool, int, bytes] | None:
        """Read one RFC 6455 frame; returns `(fin, opcode, payload)` or `None` on EOF/shutdown."""
        head = self._recv_exact(2, stop_event=stop_event)
        if head is None:
            return None
        b0, b1 = head[0], head[1]
        fin = bool(b0 & 0x80)
        rsv = b0 & 0x70
        opcode = b0 & 0x0F
        masked = bool(b1 & 0x80)
        length = b1 & 0x7F

        if rsv != 0:
            raise WebSocketProtocolError("Non-zero RSV bits without negotiated extension", 1002)
        if require_masked and not masked:
            raise WebSocketProtocolError("Client-to-server WebSocket frames must be masked", 1002)
        if opcode >= 0x8 and (not fin or length > 125):
            raise WebSocketProtocolError("Control frames must not be fragmented or exceed 125 bytes", 1002)

        if length == 126:
            ext = self._recv_exact(2, stop_event=stop_event)
            if ext is None:
                return None
            length = struct.unpack("!H", ext)[0]
        elif length == 127:
            ext = self._recv_exact(8, stop_event=stop_event)
            if ext is None:
                return None
            length = struct.unpack("!Q", ext)[0]

        if length > self._max_payload_bytes:
            raise WebSocketProtocolError(
                f"WebSocket payload {length} exceeds max {self._max_payload_bytes} bytes",
                1009,
            )

        mask_key: bytes | None = None
        if masked:
            mask_key = self._recv_exact(4, stop_event=stop_event)
            if mask_key is None:
                return None

        payload = self._recv_exact(length, stop_event=stop_event)
        if payload is None:
            return None

        if mask_key is not None:
            payload = _apply_mask(payload, mask_key)

        return (fin, opcode, payload)

    def recv_message(
        self,
        *,
        stop_event: threading.Event | None = None,
    ) -> tuple[int, bytes] | None:
        """Read a complete WebSocket message (reassembling fragments and answering Pings)."""
        fragment_opcode: int | None = None
        fragments: list[bytes] = []
        buffered_len = 0

        while True:
            frame = self.recv_frame(stop_event=stop_event, require_masked=True)
            if frame is None:
                return None
            fin, opcode, payload = frame

            if opcode == OPCODE_PING:
                self.send_pong(payload)
                continue
            if opcode == OPCODE_PONG:
                continue
            if opcode == OPCODE_CLOSE:
                return (OPCODE_CLOSE, payload)

            if opcode == OPCODE_CONTINUATION:
                if fragment_opcode is None:
                    raise WebSocketProtocolError("Unexpected continuation frame", 1002)
                buffered_len += len(payload)
                if buffered_len > self._max_payload_bytes:
                    raise WebSocketProtocolError("Fragmented message exceeds max payload size", 1009)
                fragments.append(payload)
                if fin:
                    return (fragment_opcode, b"".join(fragments))
            elif opcode in (OPCODE_TEXT, OPCODE_BINARY):
                if fragment_opcode is not None:
                    raise WebSocketProtocolError("New data frame received during fragmented message", 1002)
                if fin:
                    return (opcode, payload)
                fragment_opcode = opcode
                fragments = [payload]
                buffered_len = len(payload)
            else:
                raise WebSocketProtocolError(f"Unsupported WebSocket opcode {opcode}", 1002)


class WebSocketHub:
    """Manages active WebSocket clients and broadcasts live engine telemetry at ~30 Hz."""

    def __init__(
        self,
        telemetry_provider: Callable[[], dict[str, Any]],
        *,
        state_provider: Callable[[], dict[str, Any]] | None = None,
        telemetry_hz: float = 30.0,
    ) -> None:
        if isinstance(telemetry_hz, bool) or not isinstance(telemetry_hz, (int, float)):
            raise TypeError(f"telemetry_hz must be a number, got {type(telemetry_hz).__name__}")
        hz = float(telemetry_hz)
        if not (1.0 <= hz <= 60.0):
            raise ValueError(f"telemetry_hz must be between 1.0 and 60.0, got {hz}")
        self._telemetry_provider = telemetry_provider
        self._state_provider = state_provider
        self._telemetry_hz = hz

        self._lock = threading.Lock()
        self._clients: set[WebSocketConnection] = set()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def telemetry_hz(self) -> float:
        return self._telemetry_hz

    @property
    def client_count(self) -> int:
        with self._lock:
            return len(self._clients)

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            thread = threading.Thread(
                target=self._broadcast_loop,
                name="openrgb-ring-synth-ws-hub",
                daemon=True,
            )
            self._thread = thread
            thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        with self._lock:
            clients = list(self._clients)
            self._clients.clear()
            thread = self._thread

        for client in clients:
            client.close(code=1001, reason="Server shutting down")

        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)

        with self._lock:
            if thread is None or not thread.is_alive():
                self._thread = None

    def serve_connection(self, sock: socket.socket) -> None:
        """Register an upgraded WebSocket socket and handle incoming frames until disconnect."""
        conn = WebSocketConnection(sock)
        with self._lock:
            if self._stop_event.is_set():
                conn.close(code=1001, reason="Server shutting down")
                return
            self._clients.add(conn)

        try:
            # Push one immediate telemetry frame on connect so the UI paints with zero delay.
            try:
                conn.send_json(self._telemetry_provider())
            except Exception:
                pass

            while not self._stop_event.is_set() and not conn.is_closed:
                msg = conn.recv_message(stop_event=self._stop_event)
                if msg is None:
                    break
                opcode, payload = msg
                if opcode == OPCODE_CLOSE:
                    conn.close(code=1000, reason="Normal closure")
                    break
                if opcode == OPCODE_TEXT:
                    self._handle_text_message(conn, payload)
        except WebSocketProtocolError as exc:
            conn.close(code=exc.close_code, reason=str(exc))
        except OSError:
            pass
        finally:
            with self._lock:
                self._clients.discard(conn)
            conn.close(code=1000)

    def _handle_text_message(self, conn: WebSocketConnection, payload: bytes) -> None:
        try:
            text = payload.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise WebSocketProtocolError("Invalid UTF-8 in WebSocket text frame", 1007) from exc
        try:
            data = json.loads(text, parse_constant=_reject_json_constant)
        except (json.JSONDecodeError, ValueError):
            conn.send_json({"type": "error", "error": "Invalid JSON message"})
            return
        if not isinstance(data, dict):
            return
        msg_type = data.get("type")
        if msg_type == "ping":
            conn.send_json({"type": "pong", "ts": data.get("ts")})
        elif msg_type == "get_state" and self._state_provider is not None:
            conn.send_json({"type": "state", "state": self._state_provider()})
        elif msg_type == "get_telemetry":
            conn.send_json(self._telemetry_provider())

    def _broadcast_loop(self) -> None:
        period = 1.0 / self._telemetry_hz
        while not self._stop_event.is_set():
            started = time.monotonic()
            with self._lock:
                snapshot = list(self._clients)

            if snapshot:
                try:
                    encoded = encode_frame(
                        OPCODE_TEXT,
                        json.dumps(
                            self._telemetry_provider(),
                            separators=(",", ":"),
                            allow_nan=False,
                        ).encode("utf-8"),
                    )
                except Exception:
                    encoded = b""

                if encoded:
                    dead: list[WebSocketConnection] = []
                    for client in snapshot:
                        if not client._send_raw(encoded):
                            dead.append(client)
                    if dead:
                        with self._lock:
                            for client in dead:
                                self._clients.discard(client)
                        for client in dead:
                            client.close(code=1006)

            elapsed = time.monotonic() - started
            wait_s = max(0.001, period - elapsed)
            self._stop_event.wait(timeout=wait_s)
