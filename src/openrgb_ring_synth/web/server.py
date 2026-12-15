"""Localhost-only threaded HTTP + RFC 6455 WebSocket server for openrgb-ring-synth."""

from __future__ import annotations

from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import mimetypes
from pathlib import Path
import socket
import threading
from typing import Any, Final
from urllib.parse import unquote, urlsplit

from openrgb_ring_synth.compositor.base import require_int
from openrgb_ring_synth.engine import RingSynthEngine
from openrgb_ring_synth.web.api import MAX_API_BODY_BYTES, ApiResponse, ApiRouter
from openrgb_ring_synth.web.ws import (
    WebSocketHandshakeError,
    WebSocketHub,
    build_handshake_response,
    validate_upgrade_headers,
)

LOCALHOST_HOSTS: Final[frozenset[str]] = frozenset({"127.0.0.1", "localhost", "::1"})
DEFAULT_WEB_HOST: Final[str] = "127.0.0.1"
DEFAULT_WEB_PORT: Final[int] = 8765
STATIC_DIR: Final[Path] = Path(__file__).resolve().parent / "static"

_MIME_OVERRIDES: Final[dict[str, str]] = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
}


def validate_localhost_host(host: str) -> str:
    """Enforce strictly localhost-only bind addresses (`127.0.0.1`, `localhost`, `::1`)."""
    if not isinstance(host, str):
        raise TypeError(f"host must be a str, got {type(host).__name__}")
    trimmed = host.strip()
    if trimmed not in LOCALHOST_HOSTS:
        raise ValueError(
            f"Refusing non-localhost bind address {host!r}; "
            "web control surface is strictly restricted to 127.0.0.1, localhost, or ::1"
        )
    return trimmed


class StaticPathError(ValueError):
    """Raised when a static asset URL attempts path traversal or contains unsafe characters."""


def resolve_static_file(static_root: Path, url_path: str) -> Path | None:
    """Safely resolve a URL path strictly inside `static_root` without traversal or symlink escape."""
    if "\\" in url_path or "\x00" in url_path:
        raise StaticPathError("Disallowed characters in static asset path")
    decoded = unquote(url_path)
    if "\\" in decoded or "\x00" in decoded:
        raise StaticPathError("Disallowed encoded characters in static asset path")

    cleaned = decoded.lstrip("/")
    if not cleaned:
        cleaned = "index.html"

    segments = cleaned.split("/")
    for seg in segments:
        if seg in ("", ".", ".."):
            raise StaticPathError(f"Path traversal or empty segment rejected in {url_path!r}")

    root = static_root.resolve()
    candidate = (root / Path(*segments)).resolve()
    if not candidate.is_relative_to(root):
        raise StaticPathError(f"Resolved path escapes static root: {url_path!r}")
    if not candidate.is_file():
        return None
    return candidate


def guess_content_type(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in _MIME_OVERRIDES:
        return _MIME_OVERRIDES[ext]
    guessed, _encoding = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


class _LocalThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        *,
        ipv6: bool = False,
    ) -> None:
        self.address_family = socket.AF_INET6 if ipv6 else socket.AF_INET
        super().__init__(server_address, handler_cls)


class LocalWebServer:
    """Localhost-only HTTP + RFC 6455 WebSocket server exposing REST API, telemetry, and Web UI."""

    def __init__(
        self,
        engine: RingSynthEngine,
        *,
        host: str = DEFAULT_WEB_HOST,
        port: int = DEFAULT_WEB_PORT,
        static_dir: str | Path = STATIC_DIR,
        telemetry_hz: float = 30.0,
        log_fn: Callable[[str], None] | None = None,
    ) -> None:
        self._host = validate_localhost_host(host)
        self._requested_port = require_int(port, "port", min_value=0, max_value=65535)
        self._bound_port: int = self._requested_port
        self._engine = engine
        self._static_root = Path(static_dir).resolve()
        self._router = ApiRouter(engine)
        self._ws_hub = WebSocketHub(
            engine.get_telemetry,
            state_provider=engine.get_state,
            telemetry_hz=telemetry_hz,
        )
        self._log_fn = log_fn

        self._lock = threading.Lock()
        self._httpd: _LocalThreadingHTTPServer | None = None
        self._serve_thread: threading.Thread | None = None
        self._ws_threads: set[threading.Thread] = set()
        self._running = False

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        return self._bound_port

    @property
    def url(self) -> str:
        formatted_host = f"[{self._host}]" if ":" in self._host else self._host
        return f"http://{formatted_host}:{self._bound_port}"

    @property
    def ws_url(self) -> str:
        formatted_host = f"[{self._host}]" if ":" in self._host else self._host
        return f"ws://{formatted_host}:{self._bound_port}/ws"

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running

    @property
    def ws_hub(self) -> WebSocketHub:
        return self._ws_hub

    @property
    def router(self) -> ApiRouter:
        return self._router

    def _register_ws_thread(self, thread: threading.Thread) -> None:
        with self._lock:
            self._ws_threads.add(thread)

    def _unregister_ws_thread(self, thread: threading.Thread) -> None:
        with self._lock:
            self._ws_threads.discard(thread)

    def _make_handler_class(self) -> type[BaseHTTPRequestHandler]:
        owner = self

        class RequestHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            # Unbuffered SocketIO prevents readline() from consuming pipelined WebSocket bytes.
            rbufsize = 0

            def log_message(self, format: str, *args: Any) -> None:
                if owner._log_fn is not None:
                    owner._log_fn(format % args)

            def _send_bytes(
                self,
                status: int,
                body: bytes,
                content_type: str,
                *,
                extra_headers: dict[str, str] | None = None,
                head_only: bool = False,
            ) -> None:
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("Connection", "close")
                    if extra_headers:
                        for key, value in extra_headers.items():
                            self.send_header(key, value)
                    self.end_headers()
                    if not head_only and body:
                        self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass
                self.close_connection = True

            def _send_api_response(self, resp: ApiResponse, *, head_only: bool = False) -> None:
                headers = {"Cache-Control": "no-store"}
                headers.update(resp.headers)
                self._send_bytes(
                    resp.status,
                    resp.to_json_bytes(),
                    "application/json; charset=utf-8",
                    extra_headers=headers,
                    head_only=head_only,
                )

            def _read_request_body(self) -> tuple[bytes | None, ApiResponse | None]:
                raw_len = self.headers.get("Content-Length")
                if raw_len is None or raw_len == "":
                    return b"", None
                try:
                    length = int(raw_len)
                except ValueError:
                    return None, ApiResponse(
                        status=400,
                        body={"error": "Invalid Content-Length header", "code": "bad_request"},
                    )
                if length < 0:
                    return None, ApiResponse(
                        status=400,
                        body={"error": "Negative Content-Length header", "code": "bad_request"},
                    )
                if length > MAX_API_BODY_BYTES:
                    return None, ApiResponse(
                        status=413,
                        body={
                            "error": f"Request body exceeds {MAX_API_BODY_BYTES} bytes",
                            "code": "payload_too_large",
                        },
                    )
                if length == 0:
                    return b"", None
                chunks: list[bytes] = []
                remaining = length
                while remaining > 0:
                    chunk = self.rfile.read(remaining)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    remaining -= len(chunk)
                return b"".join(chunks), None

            def _handle_websocket_upgrade(self) -> None:
                try:
                    accept_key = validate_upgrade_headers(dict(self.headers.items()))
                except WebSocketHandshakeError as exc:
                    self._send_api_response(
                        ApiResponse(status=400, body={"error": str(exc), "code": "bad_request"})
                    )
                    return

                try:
                    self.connection.sendall(build_handshake_response(accept_key))
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    self.close_connection = True
                    return
                self.close_connection = True
                current = threading.current_thread()
                owner._register_ws_thread(current)
                try:
                    owner._ws_hub.serve_connection(self.connection)
                finally:
                    owner._unregister_ws_thread(current)

            def _dispatch_request(self, method: str) -> None:
                parsed = urlsplit(self.path)
                url_path = parsed.path

                if url_path == "/ws":
                    if method != "GET":
                        self._send_api_response(
                            ApiResponse(
                                status=405,
                                body={"error": "Method not allowed", "code": "method_not_allowed"},
                                headers={"Allow": "GET"},
                            )
                        )
                        return
                    self._handle_websocket_upgrade()
                    return

                if url_path.startswith("/api/"):
                    body, err_resp = self._read_request_body()
                    if err_resp is not None:
                        self._send_api_response(err_resp, head_only=(method == "HEAD"))
                        return
                    api_method = "GET" if method == "HEAD" else method
                    resp = owner._router.dispatch(api_method, url_path, body or b"")
                    self._send_api_response(resp, head_only=(method == "HEAD"))
                    return

                if method not in ("GET", "HEAD"):
                    self._send_api_response(
                        ApiResponse(
                            status=405,
                            body={"error": f"Method {method} not allowed", "code": "method_not_allowed"},
                            headers={"Allow": "GET, HEAD"},
                        )
                    )
                    return

                try:
                    asset = resolve_static_file(owner._static_root, url_path)
                except StaticPathError as exc:
                    self._send_api_response(
                        ApiResponse(status=400, body={"error": str(exc), "code": "bad_request"}),
                        head_only=(method == "HEAD"),
                    )
                    return

                if asset is None:
                    self._send_api_response(
                        ApiResponse(
                            status=HTTPStatus.NOT_FOUND,
                            body={"error": f"Asset not found: {url_path}", "code": "not_found"},
                        ),
                        head_only=(method == "HEAD"),
                    )
                    return

                try:
                    data = asset.read_bytes()
                except OSError:
                    self._send_api_response(
                        ApiResponse(status=500, body={"error": "Failed to read asset", "code": "internal_error"}),
                        head_only=(method == "HEAD"),
                    )
                    return

                self._send_bytes(
                    HTTPStatus.OK,
                    data,
                    guess_content_type(asset),
                    extra_headers={"Cache-Control": "no-cache"},
                    head_only=(method == "HEAD"),
                )

            def do_GET(self) -> None:
                self._dispatch_request("GET")

            def do_HEAD(self) -> None:
                self._dispatch_request("HEAD")

            def do_POST(self) -> None:
                self._dispatch_request("POST")

            def do_PUT(self) -> None:
                self._dispatch_request("PUT")

            def do_PATCH(self) -> None:
                self._dispatch_request("PATCH")

            def do_DELETE(self) -> None:
                self._dispatch_request("DELETE")

        return RequestHandler

    def start(self) -> None:
        """Bind the localhost socket and start HTTP + WebSocket broadcast threads."""
        with self._lock:
            if self._running:
                return
            ipv6 = self._host == "::1"
            httpd = _LocalThreadingHTTPServer(
                (self._host, self._requested_port),
                self._make_handler_class(),
                ipv6=ipv6,
            )
            self._httpd = httpd
            self._bound_port = int(httpd.server_address[1])
            self._running = True
            self._ws_hub.start()
            serve_thread = threading.Thread(
                target=httpd.serve_forever,
                kwargs={"poll_interval": 0.05},
                name=f"openrgb-ring-synth-http-{self._bound_port}",
                daemon=True,
            )
            self._serve_thread = serve_thread
            serve_thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        """Cleanly close all WebSocket clients, stop HTTP server, and join all threads."""
        with self._lock:
            if not self._running:
                return
            self._running = False
            httpd = self._httpd
            self._httpd = None
            serve_thread = self._serve_thread
            self._serve_thread = None

        # Close active WebSocket clients first so WS handler threads exit immediately.
        self._ws_hub.stop(timeout=timeout)

        if httpd is not None:
            try:
                httpd.shutdown()
            except Exception:
                pass
            try:
                httpd.server_close()
            except Exception:
                pass

        if serve_thread is not None and serve_thread.is_alive():
            serve_thread.join(timeout=timeout)

        with self._lock:
            ws_threads = list(self._ws_threads)
        for thread in ws_threads:
            if thread.is_alive() and thread is not threading.current_thread():
                thread.join(timeout=timeout)

    def __enter__(self) -> LocalWebServer:
        self.start()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.stop()
