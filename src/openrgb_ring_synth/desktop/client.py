"""Pure-stdlib localhost HTTP REST + RFC 6455 WebSocket client for OpenRGB Ring Synth."""

from __future__ import annotations

import base64
from collections.abc import Callable
import hashlib
from http.client import HTTPConnection
import json
import os
import socket
import struct
import threading
import time
from typing import Any
from urllib.parse import quote, urlsplit

_WS_MAGIC = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class EngineApiError(RuntimeError):
    """Raised when the local Ring Synth HTTP API returns an error or is unreachable."""

    def __init__(self, message: str, *, status: int = 0) -> None:
        super().__init__(message)
        self.status = status


class _SocketBuffer:
    """Minimal buffered socket reader preserving any bytes pipelined after HTTP upgrade."""

    def __init__(self, sock: socket.socket, initial: bytes = b"") -> None:
        self._sock = sock
        self._buf = bytearray(initial)

    def read_exact(self, count: int) -> bytes:
        while len(self._buf) < count:
            chunk = self._sock.recv(max(4096, count - len(self._buf)))
            if not chunk:
                raise EOFError("WebSocket connection closed")
            self._buf.extend(chunk)
        out = bytes(self._buf[:count])
        del self._buf[:count]
        return out


def _encode_client_ws_frame(opcode: int, payload: bytes = b"") -> bytes:
    """Encode an RFC 6455 masked client->server WebSocket frame."""
    mask_key = os.urandom(4)
    header = bytearray()
    header.append(0x80 | (opcode & 0x0F))
    n = len(payload)
    if n < 126:
        header.append(0x80 | n)
    elif n < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", n))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", n))
    header.extend(mask_key)
    masked = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
    return bytes(header) + masked


def _read_ws_frame(reader: _SocketBuffer) -> tuple[int, bytes]:
    """Read one RFC 6455 WebSocket frame from server."""
    first_two = reader.read_exact(2)
    b0, b1 = first_two[0], first_two[1]
    opcode = b0 & 0x0F
    masked = bool(b1 & 0x80)
    length = b1 & 0x7F
    if length == 126:
        length = struct.unpack("!H", reader.read_exact(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", reader.read_exact(8))[0]
    mask_key = reader.read_exact(4) if masked else b""
    payload = reader.read_exact(length) if length else b""
    if masked:
        payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
    return opcode, payload


class EngineClient:
    """Thread-safe localhost REST + WebSocket client for the OpenRGB Ring Synth daemon."""

    def __init__(self, base_url: str = "http://127.0.0.1:8765", *, timeout_s: float = 3.0) -> None:
        parsed = urlsplit(base_url)
        host = parsed.hostname or "127.0.0.1"
        if host not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError(f"Refusing non-localhost engine URL: {base_url!r}")
        self._host = host
        self._port = parsed.port or 8765
        self._timeout_s = float(timeout_s)

        self._ws_stop = threading.Event()
        self._ws_thread: threading.Thread | None = None
        self._ws_sock: socket.socket | None = None
        self._ws_lock = threading.Lock()

    @property
    def base_url(self) -> str:
        return f"http://{self._host}:{self._port}"

    # ------------------------------------------------------------------
    # Synchronous REST helpers (call from worker thread to keep UI fluid)
    # ------------------------------------------------------------------

    def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | list[Any] | None = None,
    ) -> dict[str, Any]:
        body = b""
        headers = {"Accept": "application/json"}
        if payload is not None:
            body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json"

        conn = HTTPConnection(self._host, self._port, timeout=self._timeout_s)
        try:
            conn.request(method, path, body=body if payload is not None else None, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
        except OSError as exc:
            raise EngineApiError(f"Cannot reach Ring Synth engine at {self.base_url}: {exc}") from exc
        finally:
            conn.close()

        text = raw.decode("utf-8", errors="replace")
        try:
            data = json.loads(text) if text else {}
        except json.JSONDecodeError as exc:
            raise EngineApiError(f"Invalid JSON from {path}: {exc}", status=resp.status) from exc

        if resp.status >= 400:
            msg = data.get("error", f"HTTP {resp.status}") if isinstance(data, dict) else f"HTTP {resp.status}"
            raise EngineApiError(str(msg), status=resp.status)
        if not isinstance(data, dict):
            return {"data": data}
        return data

    def get_state(self) -> dict[str, Any]:
        return self._request("GET", "/api/v1/state")

    def get_telemetry(self) -> dict[str, Any]:
        return self._request("GET", "/api/v1/telemetry")

    def patch_engine(self, patch: dict[str, Any]) -> dict[str, Any]:
        return self._request("PATCH", "/api/v1/engine", patch)

    def activate_preset(self, preset_id: str) -> dict[str, Any]:
        return self._request("POST", f"/api/v1/presets/{quote(preset_id, safe='')}/activate")

    def save_preset(self, preset_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        return self._request("PUT", f"/api/v1/presets/{quote(preset_id, safe='')}", payload)

    def duplicate_preset(
        self,
        source_id: str,
        new_id: str,
        *,
        new_name: str | None = None,
        overwrite: bool = False,
        activate: bool = True,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/api/v1/presets/{quote(source_id, safe='')}/duplicate",
            {
                "new_id": new_id,
                "new_name": new_name,
                "overwrite": overwrite,
                "activate": activate,
            },
        )

    def delete_preset(self, preset_id: str) -> dict[str, Any]:
        return self._request("DELETE", f"/api/v1/presets/{quote(preset_id, safe='')}")

    def add_layer(self, layer_spec: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/api/v1/layers", layer_spec)

    def patch_layer(self, layer_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        return self._request("PATCH", f"/api/v1/layers/{quote(layer_id, safe='')}", patch)

    def delete_layer(self, layer_id: str) -> dict[str, Any]:
        return self._request("DELETE", f"/api/v1/layers/{quote(layer_id, safe='')}")

    def reorder_layers(self, layer_ids: list[str]) -> dict[str, Any]:
        return self._request("POST", "/api/v1/layers/reorder", {"layer_ids": layer_ids})

    def patch_band(self, band_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        return self._request("PATCH", f"/api/v1/bands/{quote(band_id, safe='')}", patch)

    def get_audio_sources(self) -> dict[str, Any]:
        return self._request("GET", "/api/v1/audio/sources")

    def set_audio_device(self, device: str) -> dict[str, Any]:
        return self._request("PATCH", "/api/v1/audio", {"device": device})

    def apply_halo2_layout(
        self,
        fan_count: int,
        *,
        controller_name: str | None = None,
        zone_index: int | None = None,
        total_leds: int | None = None,
        persist: bool = True,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"fan_count": int(fan_count), "persist": bool(persist)}
        if controller_name is not None:
            payload["controller_name"] = controller_name
        if zone_index is not None:
            payload["zone_index"] = int(zone_index)
        if total_leds is not None:
            payload["total_leds"] = int(total_leds)
        return self._request("POST", "/api/v1/topology/halo2", payload)

    def probe_mapper(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/api/v1/mapper/probe", payload)

    def exit_mapper(self) -> dict[str, Any]:
        return self._request("POST", "/api/v1/mapper/exit")

    # ------------------------------------------------------------------
    # Background WebSocket telemetry stream
    # ------------------------------------------------------------------

    def start_telemetry_stream(
        self,
        on_message: Callable[[dict[str, Any]], None],
        on_status: Callable[[bool], None],
    ) -> None:
        if self._ws_thread is not None and self._ws_thread.is_alive():
            return
        self._ws_stop.clear()
        thread = threading.Thread(
            target=self._ws_loop,
            args=(on_message, on_status),
            name="openrgb-ring-synth-desktop-ws",
            daemon=True,
        )
        self._ws_thread = thread
        thread.start()

    def stop_telemetry_stream(self) -> None:
        self._ws_stop.set()
        with self._ws_lock:
            sock = self._ws_sock
            self._ws_sock = None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        thread = self._ws_thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.5)
        self._ws_thread = None

    def _ws_loop(
        self,
        on_message: Callable[[dict[str, Any]], None],
        on_status: Callable[[bool], None],
    ) -> None:
        backoff = 0.4
        while not self._ws_stop.is_set():
            sock: socket.socket | None = None
            connected = False
            try:
                sock = socket.create_connection((self._host, self._port), timeout=2.5)
                sock.settimeout(2.5)
                ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
                expected_accept = base64.b64encode(
                    hashlib.sha1((ws_key + _WS_MAGIC).encode("ascii")).digest()
                ).decode("ascii")

                req = (
                    f"GET /ws HTTP/1.1\r\n"
                    f"Host: {self._host}:{self._port}\r\n"
                    f"Upgrade: websocket\r\n"
                    f"Connection: Upgrade\r\n"
                    f"Sec-WebSocket-Key: {ws_key}\r\n"
                    f"Sec-WebSocket-Version: 13\r\n"
                    f"\r\n"
                ).encode("ascii")
                sock.sendall(req)

                header_buf = bytearray()
                while b"\r\n\r\n" not in header_buf:
                    chunk = sock.recv(1024)
                    if not chunk:
                        raise EOFError("WebSocket handshake closed")
                    header_buf.extend(chunk)
                    if len(header_buf) > 16384:
                        raise ValueError("WebSocket handshake header too large")

                raw_hdr, remainder = bytes(header_buf).split(b"\r\n\r\n", 1)
                header_text = raw_hdr.decode("latin-1")
                lines = header_text.split("\r\n")
                if not lines or "101" not in lines[0]:
                    raise ValueError(f"Unexpected WebSocket status: {lines[0] if lines else ''}")
                hdrs: dict[str, str] = {}
                for line in lines[1:]:
                    if ":" in line:
                        k, v = line.split(":", 1)
                        hdrs[k.strip().lower()] = v.strip()
                if hdrs.get("sec-websocket-accept") != expected_accept:
                    raise ValueError("Invalid Sec-WebSocket-Accept from server")

                with self._ws_lock:
                    self._ws_sock = sock
                sock.settimeout(1.0)
                connected = True
                backoff = 0.4
                on_status(True)

                reader = _SocketBuffer(sock, initial=remainder)
                while not self._ws_stop.is_set():
                    try:
                        opcode, payload = _read_ws_frame(reader)
                    except socket.timeout:
                        continue
                    if opcode == 0x1:  # Text frame
                        try:
                            msg = json.loads(payload.decode("utf-8"))
                        except (UnicodeDecodeError, json.JSONDecodeError):
                            continue
                        if isinstance(msg, dict):
                            on_message(msg)
                    elif opcode == 0x9:  # Ping -> reply Pong
                        try:
                            sock.sendall(_encode_client_ws_frame(0xA, payload))
                        except OSError:
                            break
                    elif opcode == 0x8:  # Close
                        break

            except Exception:
                pass
            finally:
                with self._ws_lock:
                    if self._ws_sock is sock:
                        self._ws_sock = None
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass
                if connected:
                    on_status(False)

            if not self._ws_stop.is_set():
                self._ws_stop.wait(backoff)
                backoff = min(2.0, backoff * 1.5)
