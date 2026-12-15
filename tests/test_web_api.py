"""HTTP REST API, localhost security, static path safety, and RFC 6455 WebSocket tests (KSL-04)."""

from __future__ import annotations

import base64
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import threading
import time
from typing import Any

import pytest

from openrgb_ring_synth.engine import RingSynthEngine
from openrgb_ring_synth.topology.store import create_default_halo2_topology, load_topology
from openrgb_ring_synth.web.server import (
    LocalWebServer,
    StaticPathError,
    resolve_static_file,
    validate_localhost_host,
)
from openrgb_ring_synth.web.ws import (
    OPCODE_CLOSE,
    OPCODE_PING,
    OPCODE_PONG,
    OPCODE_TEXT,
    compute_accept_key,
    encode_close_payload,
    encode_frame,
)

REPO_PRESETS_DIR = Path(__file__).resolve().parents[1] / "presets"


def _copy_starter_presets(dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    for src in REPO_PRESETS_DIR.glob("*.json"):
        shutil.copy2(src, dest / src.name)
    return dest


def _http_json(
    port: int,
    method: str,
    path: str,
    body: Any = None,
) -> tuple[int, dict[str, str], Any]:
    conn = HTTPConnection("127.0.0.1", port, timeout=3.0)
    try:
        headers: dict[str, str] = {}
        raw: bytes | None = None
        if body is not None:
            if isinstance(body, (bytes, bytearray)):
                raw = bytes(body)
            elif isinstance(body, str):
                raw = body.encode("utf-8")
            else:
                raw = json.dumps(body).encode("utf-8")
                headers["Content-Type"] = "application/json"
        conn.request(method, path, body=raw, headers=headers)
        resp = conn.getresponse()
        resp_body = resp.read()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        parsed: Any
        if resp_headers.get("content-type", "").startswith("application/json") and resp_body:
            parsed = json.loads(resp_body.decode("utf-8"))
        else:
            parsed = resp_body
        return resp.status, resp_headers, parsed
    finally:
        conn.close()


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise EOFError("Unexpected EOF reading WebSocket frame")
        buf.extend(chunk)
    return bytes(buf)


def _ws_read_server_frame(sock: socket.socket) -> tuple[bool, int, bytes]:
    b0, b1 = _recv_exact(sock, 2)
    fin = bool(b0 & 0x80)
    opcode = b0 & 0x0F
    masked = bool(b1 & 0x80)
    assert not masked, "RFC 6455 forbids masked frames from server to client"
    length = b1 & 0x7F
    if length == 126:
        length = struct.unpack("!H", _recv_exact(sock, 2))[0]
    elif length == 127:
        length = struct.unpack("!Q", _recv_exact(sock, 8))[0]
    payload = _recv_exact(sock, length)
    return fin, opcode, payload


def _ws_connect(port: int) -> socket.socket:
    sock = socket.create_connection(("127.0.0.1", port), timeout=3.0)
    key = base64.b64encode(os.urandom(16)).decode("ascii")
    expected_accept = compute_accept_key(key)
    request = (
        f"GET /ws HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{port}\r\n"
        f"Upgrade: websocket\r\n"
        f"Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\n"
        f"Sec-WebSocket-Version: 13\r\n"
        f"\r\n"
    ).encode("ascii")
    sock.sendall(request)

    # The server can send its first frame immediately after the 101 response.
    # Read only through the delimiter, leaving all frame bytes for the decoder.
    header_buf = bytearray()
    while not header_buf.endswith(b"\r\n\r\n"):
        header_buf.extend(_recv_exact(sock, 1))
        assert len(header_buf) <= 16384, "Oversized WebSocket handshake"
    raw_headers = bytes(header_buf[:-4])
    lines = raw_headers.decode("ascii").split("\r\n")
    assert lines[0] == "HTTP/1.1 101 Switching Protocols"
    hdrs: dict[str, str] = {}
    for line in lines[1:]:
        k, v = line.split(":", 1)
        hdrs[k.strip().lower()] = v.strip()
    assert hdrs.get("upgrade", "").lower() == "websocket"
    assert hdrs.get("sec-websocket-accept") == expected_accept
    return sock


def test_rfc6455_accept_key_standard_vector() -> None:
    """Verify exact RFC 6455 Section 1.3 handshake accept key vector."""
    assert compute_accept_key("dGhlIHNhbXBsZSBub25jZQ==") == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="


@pytest.mark.parametrize("bad_host", ["0.0.0.0", "::", "192.168.1.42", "10.0.0.1", "example.com", ""])
def test_non_localhost_bind_rejected(tmp_path: Path, bad_host: str) -> None:
    """Strictly reject non-localhost hosts per Builder Invariant #3."""
    with pytest.raises(ValueError):
        validate_localhost_host(bad_host)

    engine = RingSynthEngine(
        topology=create_default_halo2_topology(),
        topology_path=tmp_path / "topology.json",
        presets_dir=_copy_starter_presets(tmp_path / "presets"),
        enable_audio=False,
        enable_sdk=False,
    )
    with pytest.raises(ValueError):
        LocalWebServer(engine, host=bad_host, port=0)


def test_static_assets_and_path_traversal_rejection(tmp_path: Path) -> None:
    """Serve modular frontend assets with accurate MIME types and reject all traversal attempts."""
    presets_dir = _copy_starter_presets(tmp_path / "presets")
    engine = RingSynthEngine(
        topology=create_default_halo2_topology(),
        topology_path=tmp_path / "topology.json",
        presets_dir=presets_dir,
        enable_audio=False,
        enable_sdk=False,
    )

    with LocalWebServer(engine, host="127.0.0.1", port=0) as server:
        expected_assets = [
            ("/", "text/html"),
            ("/tokens.css", "text/css"),
            ("/styles.css", "text/css"),
            ("/app.js", "application/javascript"),
            ("/api.js", "application/javascript"),
            ("/components/statusBar.js", "application/javascript"),
            ("/components/themePanel.js", "application/javascript"),
            ("/components/presetBar.js", "application/javascript"),
            ("/components/bandMeters.js", "application/javascript"),
            ("/components/ringPreview.js", "application/javascript"),
            ("/components/layerStack.js", "application/javascript"),
            ("/components/mapperPanel.js", "application/javascript"),
        ]
        for path, mime_prefix in expected_assets:
            status, headers, body = _http_json(server.port, "GET", path)
            assert status == 200, f"Asset {path} failed with {status}"
            assert headers["content-type"].startswith(mime_prefix), f"Bad MIME for {path}: {headers}"
            assert len(body) > 50

        # Raw TCP path traversal attacks (bypassing HTTP client normalization)
        for traversal in (
            "/../models.py",
            "/%2e%2e/models.py",
            "/components/../../server.py",
            "/..%5cserver.py",
        ):
            with socket.create_connection(("127.0.0.1", server.port), timeout=2.0) as raw_sock:
                raw_sock.sendall(
                    f"GET {traversal} HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n".encode("ascii")
                )
                response = raw_sock.recv(4096).decode("utf-8", errors="replace")
            status_line = response.split("\r\n", 1)[0]
            assert " 400 " in status_line or " 404 " in status_line, f"Traversal {traversal} got {status_line}"
            assert "class RingSynthEngine" not in response
            assert "class LocalWebServer" not in response

        # Direct unit check on resolve_static_file traversal guard
        with pytest.raises(StaticPathError):
            resolve_static_file(server._static_root, "/../server.py")


def test_full_rest_api_endpoints_and_error_semantics(tmp_path: Path) -> None:
    """Exercise every /api/v1/* endpoint, persistence, validation errors, 404, 405, and 409."""
    presets_dir = _copy_starter_presets(tmp_path / "presets")
    topo_path = tmp_path / "topology.json"
    engine = RingSynthEngine(
        topology=create_default_halo2_topology(total_leds=24),
        topology_path=topo_path,
        presets_dir=presets_dir,
        initial_preset="ice-comet-bass-flash",
        enable_audio=False,
        enable_sdk=False,
    )

    with LocalWebServer(engine, host="127.0.0.1", port=0) as server:
        p = server.port

        # GET /api/v1/state
        status, _, state = _http_json(p, "GET", "/api/v1/state")
        assert status == 200
        assert state["preset"]["id"] == "ice-comet-bass-flash"
        assert len(state["layer_types"]) >= 4
        assert state["topology"]["total_leds"] == 24

        # GET /api/v1/presets
        status, _, plist = _http_json(p, "GET", "/api/v1/presets")
        assert status == 200
        preset_ids = {item["id"] for item in plist["presets"]}
        assert {"ice-comet-bass-flash", "dual-counter-comet", "ring-split-halo"} <= preset_ids

        # POST /api/v1/presets/{id}/activate
        status, _, act = _http_json(p, "POST", "/api/v1/presets/dual-counter-comet/activate")
        assert status == 200
        assert act["preset"]["id"] == "dual-counter-comet"

        # POST /api/v1/presets/{id}/duplicate -> 201, second call -> 409
        status, _, dup = _http_json(
            p,
            "POST",
            "/api/v1/presets/dual-counter-comet/duplicate",
            {"new_id": "studio-custom", "new_name": "Studio Custom", "activate": True},
        )
        assert status == 201
        assert dup["preset"]["id"] == "studio-custom"

        status, _, conflict = _http_json(
            p,
            "POST",
            "/api/v1/presets/dual-counter-comet/duplicate",
            {"new_id": "studio-custom", "overwrite": False},
        )
        assert status == 409
        assert conflict["code"] == "conflict"

        # PATCH /api/v1/engine
        status, _, eng = _http_json(
            p,
            "PATCH",
            "/api/v1/engine",
            {"master_brightness": 0.8, "gamma": 2.0, "fps": 50, "blackout": True},
        )
        assert status == 200
        assert eng["state"]["master_brightness"] == pytest.approx(0.8)
        assert eng["state"]["gamma"] == pytest.approx(2.0)
        assert eng["state"]["fps_target"] == 50
        assert eng["state"]["blackout"] is True

        status, _, _ = _http_json(p, "PATCH", "/api/v1/engine", {"blackout": False})
        assert status == 200

        # POST /api/v1/layers -> 201, PATCH /api/v1/layers/{id}, POST reorder, DELETE
        status, _, added = _http_json(
            p,
            "POST",
            "/api/v1/layers",
            {"type": "sparkle", "zone_id": "outer_ring", "band_id": "highs", "color": "#FFFFFF"},
        )
        assert status == 201
        new_layer_id = added["layer"]["id"]

        status, _, patched = _http_json(
            p,
            "PATCH",
            f"/api/v1/layers/{new_layer_id}",
            {"brightness_cap": 0.5, "params": {"density": 0.7}},
        )
        assert status == 200
        assert patched["layer"]["brightness_cap"] == pytest.approx(0.5)
        assert patched["layer"]["params"]["density"] == pytest.approx(0.7)

        layer_ids = [l["id"] for l in patched["preset"]["layers"]]
        reversed_ids = list(reversed(layer_ids))
        status, _, reordered = _http_json(
            p,
            "POST",
            "/api/v1/layers/reorder",
            {"layer_ids": reversed_ids},
        )
        assert status == 200
        assert [l["id"] for l in reordered["preset"]["layers"]] == reversed_ids

        status, _, deleted = _http_json(p, "DELETE", f"/api/v1/layers/{new_layer_id}")
        assert status == 200
        assert deleted["deleted"] is True

        # PUT /api/v1/bands & PATCH /api/v1/bands/{id}
        status, _, bpatch = _http_json(
            p,
            "PATCH",
            "/api/v1/bands/sub_bass",
            {"high_hz": 90.0, "onset_threshold": 1.5},
        )
        assert status == 200
        assert bpatch["band"]["high_hz"] == pytest.approx(90.0)

        status, _, breplace = _http_json(
            p,
            "PUT",
            "/api/v1/bands",
            {"bands": bpatch["preset"]["bands"]},
        )
        assert status == 200
        assert len(breplace["bands"]) == 4

        # PUT /api/v1/presets/{id} (saves active edits cleanly)
        status, _, saved = _http_json(p, "PUT", "/api/v1/presets/studio-custom")
        assert status == 200
        assert saved["preset"]["id"] == "studio-custom"

        # POST /api/v1/presets/import & DELETE /api/v1/presets/{id}
        import_payload = dict(saved["preset"])
        import_payload["id"] = "imported-via-http"
        import_payload["name"] = "Imported Via HTTP"
        status, _, imp = _http_json(p, "POST", "/api/v1/presets/import", {"preset": import_payload})
        assert status == 201
        assert imp["preset"]["id"] == "imported-via-http"

        status, _, del_p = _http_json(p, "DELETE", "/api/v1/presets/imported-via-http")
        assert status == 200
        assert del_p["deleted"] is True

        # GET /api/v1/topology, PUT /api/v1/topology, POST /api/v1/mapper/probe & exit
        status, _, topo_resp = _http_json(p, "GET", "/api/v1/topology")
        assert status == 200
        topo_data = dict(topo_resp["topology"])
        topo_data["name"] = "Updated Via API"

        status, _, topo_saved = _http_json(p, "PUT", "/api/v1/topology", {"topology": topo_data, "persist": True})
        assert status == 200
        assert topo_saved["topology"]["name"] == "Updated Via API"
        assert load_topology(topo_path).name == "Updated Via API"

        status, _, probe = _http_json(
            p,
            "POST",
            "/api/v1/mapper/probe",
            {"mode": "single", "led_index": 3, "color": "#00FFCC"},
        )
        assert status == 200
        assert probe["mapper"]["highlighted_indices"] == [3]
        assert probe["mapper"]["preview_colors"][3] == "#00FFCC"

        status, _, blocks = _http_json(
            p,
            "POST",
            "/api/v1/mapper/probe",
            {"mode": "blocks", "block_size": 4, "block_colors": ["#FF0000", "#00FF00"]},
        )
        assert status == 200
        assert blocks["mapper"]["probe_kind"] == "blocks"
        assert blocks["mapper"]["block_size"] == 4
        assert blocks["mapper"]["preview_colors"][:8] == ["#FF0000"] * 4 + ["#00FF00"] * 4

        status, _, bad_blocks = _http_json(
            p, "POST", "/api/v1/mapper/probe", {"mode": "blocks", "block_size": 0}
        )
        assert status == 400

        status, _, exited = _http_json(p, "POST", "/api/v1/mapper/exit")
        assert status == 200
        assert exited["mode"] == "live"

        # Error status codes: 400 malformed JSON, 404 unknown resource, 405 wrong verb + Allow header
        status, _, bad_json = _http_json(p, "PATCH", "/api/v1/engine", "{not-json")
        assert status == 400
        assert bad_json["code"] == "bad_request"

        status, _, not_found = _http_json(p, "DELETE", "/api/v1/layers/does-not-exist")
        assert status == 404
        assert not_found["code"] == "not_found"

        status, hdrs, method_err = _http_json(p, "DELETE", "/api/v1/state")
        assert status == 405
        assert method_err["code"] == "method_not_allowed"
        assert "GET" in hdrs.get("allow", "")


def test_rfc6455_websocket_telemetry_mutations_and_zero_leaked_threads(tmp_path: Path) -> None:
    """Real TCP RFC 6455 client handshake, live telemetry stream, ping/pong, REST mutation sync, clean teardown."""
    presets_dir = _copy_starter_presets(tmp_path / "presets")
    before_threads = {t.name for t in threading.enumerate()}

    with RingSynthEngine(
        topology=create_default_halo2_topology(total_leds=24),
        topology_path=tmp_path / "topology.json",
        presets_dir=presets_dir,
        enable_audio=False,
        enable_sdk=False,
    ) as engine:
        with LocalWebServer(engine, host="127.0.0.1", port=0, telemetry_hz=30.0) as server:
            sock = _ws_connect(server.port)
            try:
                # 1. Read 3 live telemetry frames from the 30 Hz broadcast hub.
                frames: list[dict[str, Any]] = []
                for _ in range(3):
                    fin, opcode, payload = _ws_read_server_frame(sock)
                    assert fin is True
                    assert opcode == OPCODE_TEXT
                    msg = json.loads(payload.decode("utf-8"))
                    assert msg["type"] == "telemetry"
                    assert len(msg["preview_colors"]) == 24
                    frames.append(msg)

                # 2. Send masked RFC 6455 Ping -> verify Pong echoes exact payload.
                mask = b"\x12\x34\x56\x78"
                sock.sendall(encode_frame(OPCODE_PING, b"hello-ws", mask_key=mask))
                pong_received = False
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline:
                    _, opcode, payload = _ws_read_server_frame(sock)
                    if opcode == OPCODE_PONG:
                        assert payload == b"hello-ws"
                        pong_received = True
                        break
                assert pong_received, "Server did not reply with RFC 6455 PONG"

                # 3. Mutate engine via REST -> verify live WebSocket telemetry reflects mutation!
                status, _, _ = _http_json(
                    server.port,
                    "POST",
                    "/api/v1/mapper/probe",
                    {"mode": "single", "led_index": 7, "color": "#FF3300"},
                )
                assert status == 200

                saw_probe = False
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline:
                    _, opcode, payload = _ws_read_server_frame(sock)
                    if opcode != OPCODE_TEXT:
                        continue
                    msg = json.loads(payload.decode("utf-8"))
                    if msg.get("mode") == "mapper" and msg["preview_colors"][7] == "#FF3300":
                        saw_probe = True
                        break
                assert saw_probe, "WebSocket telemetry did not reflect live mapper probe"

                # 4. Send masked Close frame -> server responds with Close frame cleanly.
                sock.sendall(encode_frame(OPCODE_CLOSE, encode_close_payload(1000, "done"), mask_key=mask))
                got_close = False
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline:
                    try:
                        _, opcode, _ = _ws_read_server_frame(sock)
                    except (EOFError, OSError):
                        got_close = True
                        break
                    if opcode == OPCODE_CLOSE:
                        got_close = True
                        break
                assert got_close
            finally:
                sock.close()

    after_threads = {t.name for t in threading.enumerate()}
    leaked = [
        name
        for name in (after_threads - before_threads)
        if name.startswith("openrgb-ring-synth-")
    ]
    assert leaked == [], f"Leaked threads after server/engine shutdown: {leaked}"


def test_missing_preset_returns_human_readable_404_not_errno(tmp_path: Path) -> None:
    """Regression KSL04-S2: OS FileNotFoundError returns readable 404 message, never errno '2'."""
    engine = RingSynthEngine(
        topology=create_default_halo2_topology(total_leds=24),
        topology_path=tmp_path / "topology.json",
        presets_dir=_copy_starter_presets(tmp_path / "presets"),
        enable_audio=False,
        enable_sdk=False,
    )
    with LocalWebServer(engine, host="127.0.0.1", port=0) as server:
        for method, path in (
            ("POST", "/api/v1/presets/does-not-exist/activate"),
            ("GET", "/api/v1/presets/does-not-exist"),
            ("DELETE", "/api/v1/presets/does-not-exist"),
        ):
            status, _, body = _http_json(server.port, method, path)
            assert status == 404
            assert body["code"] == "not_found"
            assert body["error"] != "2"
            assert "does-not-exist" in body["error"]


def test_strict_rfc8259_json_rejects_nan_and_infinity_rest_and_ws(tmp_path: Path) -> None:
    """Regression KSL04-S3: NaN/Infinity rejected in REST (400) and never echoed over WebSocket."""
    engine = RingSynthEngine(
        topology=create_default_halo2_topology(total_leds=24),
        topology_path=tmp_path / "topology.json",
        presets_dir=_copy_starter_presets(tmp_path / "presets"),
        enable_audio=False,
        enable_sdk=False,
    )

    def _reject_const(tok: str) -> Any:
        raise AssertionError(f"Server emitted non-RFC 8259 JSON constant: {tok!r}")

    with LocalWebServer(engine, host="127.0.0.1", port=0, telemetry_hz=20.0) as server:
        # REST strict RFC 8259 JSON rejection
        for method, path, raw in (
            ("PUT", "/api/v1/presets/nan-extra", b'{"name": "X", "bogus": NaN}'),
            ("PATCH", "/api/v1/engine", b'{"gamma": Infinity}'),
            ("POST", "/api/v1/layers", b'{"type": "solid", "brightness_cap": -Infinity}'),
        ):
            status, _, body = _http_json(server.port, method, path, raw)
            assert status == 400, f"{method} {path} with {raw!r} returned {status}"
            assert body["code"] == "bad_request"

        # WebSocket strict RFC 8259 JSON rejection (must reply with strict JSON error, never raw NaN)
        sock = _ws_connect(server.port)
        try:
            mask = b"\x01\x02\x03\x04"
            for bad_msg in (b'{"type":"ping","ts":NaN}', b'{"type":"ping","ts":Infinity}'):
                sock.sendall(encode_frame(OPCODE_TEXT, bad_msg, mask_key=mask))
                got_error = False
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline:
                    _, opcode, payload = _ws_read_server_frame(sock)
                    if opcode != OPCODE_TEXT:
                        continue
                    parsed = json.loads(payload.decode("utf-8"), parse_constant=_reject_const)
                    if parsed.get("type") == "error":
                        got_error = True
                        break
                assert got_error, f"WS did not emit strict JSON error for {bad_msg!r}"
        finally:
            sock.close()


def test_validation_consistency_save_preset_id_and_add_layer_unknown_keys(tmp_path: Path) -> None:
    """Regression KSL04-S5: reject mismatched id on metadata-only PUT preset & unknown keys on POST layers."""
    engine = RingSynthEngine(
        topology=create_default_halo2_topology(total_leds=24),
        topology_path=tmp_path / "topology.json",
        presets_dir=_copy_starter_presets(tmp_path / "presets"),
        enable_audio=False,
        enable_sdk=False,
    )
    with LocalWebServer(engine, host="127.0.0.1", port=0) as server:
        # Metadata-only PUT preset with mismatched 'id' -> 400
        status, _, body = _http_json(
            server.port,
            "PUT",
            "/api/v1/presets/test-mismatch",
            {"id": "other-id", "name": "Mismatch Metadata"},
        )
        assert status == 400
        assert body["code"] == "bad_request"

        # Metadata-only PUT preset with unknown key -> 400
        status, _, body = _http_json(
            server.port,
            "PUT",
            "/api/v1/presets/test-unknown",
            {"name": "Valid Name", "bogus_preset_field": 123},
        )
        assert status == 400
        assert body["code"] == "bad_request"

        # POST /api/v1/layers with unknown top-level key -> 400
        status, _, body = _http_json(
            server.port,
            "POST",
            "/api/v1/layers",
            {"type": "solid", "bogus_field": 123},
        )
        assert status == 400
        assert body["code"] == "bad_request"

        # POST /api/v1/layers with wrapper + unknown sibling key -> 400
        status, _, body = _http_json(
            server.port,
            "POST",
            "/api/v1/layers",
            {"layer": {"type": "solid"}, "bogus_wrapper": True},
        )
        assert status == 400
        assert body["code"] == "bad_request"
