"""Real localhost TCP socket tests for OpenRGBClient against MockOpenRGBServer."""

from __future__ import annotations

from dataclasses import replace
import math
import socket
import struct
import threading
import pytest

from openrgb_ring_synth.models import BLACK, WHITE, RgbColor
from openrgb_ring_synth.sdk import (
    HEADER_SIZE,
    ConnectionState,
    MockOpenRGBServer,
    ModeData,
    OpenRGBClient,
    OpenRGBConnectionError,
    OpenRGBProtocolError,
    PacketId,
    make_default_asus_controller,
)
from openrgb_ring_synth.sdk.protocol import (
    encode_protocol_version,
    pack_packet,
    unpack_header,
)


def _find_unused_localhost_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class _FakeClock:
    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _FaultyOpenRGBPeer:
    """Minimal localhost TCP peer that completes OpenRGB handshake then replies with corrupt bytes."""

    def __init__(self, corrupt_response: bytes, *, port: int = 0) -> None:
        self.corrupt_response = corrupt_response
        self._requested_port = port
        self.port = port
        self.query_count = 0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._conns: list[socket.socket] = []

    def __enter__(self) -> _FaultyOpenRGBPeer:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", self._requested_port))
        sock.listen(4)
        sock.settimeout(0.05)
        self._sock = sock
        self.port = int(sock.getsockname()[1])
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        with self._lock:
            conns = list(self._conns)
            self._conns.clear()
        for conn in conns:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                conn.close()
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def _recv_exact(self, conn: socket.socket, length: int) -> bytes | None:
        buf = bytearray()
        while len(buf) < length and not self._stop.is_set():
            try:
                chunk = conn.recv(length - len(buf))
            except TimeoutError:
                continue
            except OSError:
                return None
            if not chunk:
                return None
            buf.extend(chunk)
        return bytes(buf) if len(buf) == length else None

    def _serve(self) -> None:
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                conn, _addr = self._sock.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            conn.settimeout(0.05)
            with self._lock:
                self._conns.append(conn)
            try:
                while not self._stop.is_set():
                    raw_hdr = self._recv_exact(conn, HEADER_SIZE)
                    if raw_hdr is None:
                        break
                    hdr = unpack_header(raw_hdr)
                    payload = self._recv_exact(conn, hdr.data_size)
                    if payload is None:
                        break
                    if hdr.packet_id == PacketId.REQUEST_PROTOCOL_VERSION:
                        conn.sendall(
                            pack_packet(
                                0,
                                PacketId.REQUEST_PROTOCOL_VERSION,
                                encode_protocol_version(4),
                            )
                        )
                    elif hdr.packet_id == PacketId.SET_CLIENT_NAME:
                        continue
                    else:
                        with self._lock:
                            self.query_count += 1
                        conn.sendall(self.corrupt_response)
            except OSError:
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass


class TestOpenRGBClientRealSockets:
    def test_handshake_discovery_and_direct_mode_selection(self) -> None:
        with MockOpenRGBServer(protocol_version=4) as server:
            with OpenRGBClient("127.0.0.1", server.port, client_name="ring-synth-test") as client:
                assert client.is_connected is True
                assert client.connection_state == ConnectionState.CONNECTED
                assert client.protocol_version == 4

                controllers = client.get_controllers()
                assert len(controllers) == 1
                asus = controllers[0]
                assert asus.name == "ASUS PRIME B550M-A WIFI II"
                assert asus.vendor == "ASUS"
                assert asus.active_mode == 1  # Starts in Static
                assert len(asus.zones) == 2
                assert asus.zones[1].leds_count == 24
                assert len(asus.zones[1].segments) == 2

                assert client.find_controller("ASUS PRIME B550M-A WIFI II") == asus
                assert client.find_controller("b550m-a") == asus
                assert client.find_controller("nonexistent") is None

                # Select Direct mode -> should switch server active_mode from 1 to 0.
                direct_idx = client.select_direct_mode(0, asus)
                assert direct_idx == 0
                assert server.wait_for_updates(1)
                assert server.get_active_mode(0) == 0
                assert len(server.mode_updates) == 1
                assert server.mode_updates[0][1] == 0
                assert "ring-synth-test" in server.client_names

    def test_protocol_version_negotiation_and_v0_fallback(self) -> None:
        with MockOpenRGBServer(protocol_version=3) as server_v3:
            with OpenRGBClient("127.0.0.1", server_v3.port, max_protocol_version=4) as client:
                assert client.protocol_version == 3
                ctrl = client.get_controller_data(0)
                assert ctrl.vendor == "ASUS"
                assert ctrl.modes[0].brightness_max == 255
                assert ctrl.zones[1].segments == ()

        with MockOpenRGBServer(protocol_version=0, ignore_protocol_version=True) as server_v0:
            with OpenRGBClient(
                "127.0.0.1",
                server_v0.port,
                max_protocol_version=4,
                negotiation_timeout=0.08,
            ) as client:
                assert client.is_connected is True
                assert client.protocol_version == 0
                ctrl = client.get_controller_data(0)
                assert ctrl.name == "ASUS PRIME B550M-A WIFI II"
                assert ctrl.vendor == ""

    def test_select_direct_mode_falls_back_to_set_custom_mode(self) -> None:
        base = make_default_asus_controller(addressable_leds=8, active_mode=1)
        no_direct = replace(
            base,
            modes=(
                ModeData(0, "Custom", 0, 0x08, 0, 0, 0, 0, 0, 0, 1),
                ModeData(1, "Static", 1, 0x08, 0, 0, 0, 0, 0, 0, 1),
            ),
        )
        with MockOpenRGBServer(controllers=[no_direct]) as server:
            with OpenRGBClient("127.0.0.1", server.port) as client:
                res = client.select_direct_mode(0)
                assert res == -1
                assert server.wait_for_updates(1)
                assert server.custom_mode_calls == (0,)
                assert server.get_active_mode(0) == 0

    def test_zone_controller_single_led_and_resize_updates(self) -> None:
        with MockOpenRGBServer() as server:
            with OpenRGBClient("127.0.0.1", server.port) as client:
                ice = RgbColor.from_hex("#00D4FF")
                green = RgbColor.from_hex("#39FF14")

                frame = [ice if i < 8 else green for i in range(24)]
                assert client.push_zone_frame(0, 1, frame, ensure_direct=True) is True
                # 1 mode update + 1 zone update
                assert server.wait_for_updates(2)
                assert server.get_active_mode(0) == 0
                assert server.get_zone_colors(0, 1) == tuple(frame)
                # Mainboard zone 0 remains untouched (BLACK).
                assert server.get_zone_colors(0, 0) == (BLACK, BLACK)

                # Single LED update (LED index 2 == zone 1 LED 0):
                red = RgbColor(255, 0, 0)
                assert client.update_single_led(0, 2, red) is True
                assert server.wait_for_updates(3)
                assert server.get_zone_colors(0, 1)[0] == red

                # Full controller LEDs update:
                full = [RgbColor(10, 20, 30)] * 26
                assert client.update_leds(0, full) is True
                assert server.wait_for_updates(4)
                assert server.get_controller_colors(0) == tuple(full)

                # Resize zone 1 from 24 to 48 LEDs:
                assert client.resize_zone(0, 1, 48) is True
                assert server.wait_for_updates(5)
                assert server.get_controller(0).zones[1].leds_count == 48

    def test_led_mapper_probe_helpers(self) -> None:
        with MockOpenRGBServer() as server:
            with OpenRGBClient("127.0.0.1", server.port) as client:
                assert client.highlight_single_led(0, 1, 24, 5, color=WHITE) is True
                assert server.wait_for_updates(2)  # Direct mode + zone frame
                colors = server.get_zone_colors(0, 1)
                assert colors[5] == WHITE
                assert all(c == BLACK for idx, c in enumerate(colors) if idx != 5)

                ice = RgbColor.from_hex("#00D4FF")
                assert client.highlight_range(0, 1, 24, 8, 15, color=ice) is True
                assert server.wait_for_updates(3)
                colors = server.get_zone_colors(0, 1)
                assert all(colors[i] == ice for i in range(8, 16))
                assert all(colors[i] == BLACK for i in range(0, 8))
                assert all(colors[i] == BLACK for i in range(16, 24))

                assert client.blackout(0, 1, 24) is True
                assert server.wait_for_updates(4)
                assert all(c == BLACK for c in server.get_zone_colors(0, 1))

                with pytest.raises(IndexError):
                    client.highlight_single_led(0, 1, 24, 24)
                with pytest.raises(ValueError):
                    client.highlight_range(0, 1, 24, 10, 5)

    def test_unsolicited_device_list_updated_packet_handled_cleanly(self) -> None:
        with MockOpenRGBServer() as server:
            with OpenRGBClient("127.0.0.1", server.port) as client:
                assert server.push_device_list_updated() == 1
                # Query still succeeds without framing desync and records the notification.
                assert client.get_controller_count() == 1
                assert client.device_list_updates == 1

    def test_offline_degradation_and_deterministic_reconnect_backoff(self) -> None:
        closed_port = _find_unused_localhost_port()
        clock = _FakeClock(1000.0)
        client = OpenRGBClient(
            "127.0.0.1",
            closed_port,
            connect_timeout=0.1,
            reconnect_initial_delay=1.0,
            reconnect_max_delay=4.0,
            reconnect_backoff_factor=2.0,
            clock=clock,
        )

        # First attempt fails cleanly -> schedules backoff of 1.0s (next at 1001.0).
        assert client.connect() is False
        assert client.is_connected is False
        assert client.connection_state == ConnectionState.OFFLINE
        assert client.last_error is not None
        assert client.next_reconnect_at == pytest.approx(1001.0)

        # Within backoff window, ensure_connected/push return False immediately without advancing failures.
        clock.advance(0.5)
        assert client.update_zone_leds(0, 1, [BLACK] * 24) is False
        assert client.next_reconnect_at == pytest.approx(1001.0)

        # Once backoff elapses, second failure doubles delay to 2.0s (next at 1003.0).
        clock.advance(0.5)
        assert client.ensure_connected() is False
        assert client.next_reconnect_at == pytest.approx(1003.0)

        # Third failure caps at max delay 4.0s (next at 1007.0).
        clock.advance(2.0)
        assert client.ensure_connected() is False
        assert client.next_reconnect_at == pytest.approx(1007.0)

        # Queries raise OpenRGBConnectionError when offline.
        with pytest.raises(OpenRGBConnectionError):
            client.get_controller_count()

        # Server comes online on the same port -> after backoff elapses, client recovers automatically!
        with MockOpenRGBServer(port=closed_port) as server:
            clock.advance(4.0)
            frame = [RgbColor(0, 212, 255)] * 24
            assert client.push_zone_frame(0, 1, frame, ensure_direct=True) is True
            assert client.is_connected is True
            assert client.last_error is None
            assert server.wait_for_updates(2)
            assert server.get_active_mode(0) == 0
            assert server.get_zone_colors(0, 1) == tuple(frame)
            client.disconnect()

    def test_mid_session_drop_and_automatic_recovery(self) -> None:
        clock = _FakeClock(500.0)
        with MockOpenRGBServer() as server:
            client = OpenRGBClient(
                "127.0.0.1",
                server.port,
                reconnect_initial_delay=0.5,
                reconnect_max_delay=2.0,
                clock=clock,
            )
            assert client.connect() is True
            assert client.push_zone_frame(0, 1, [WHITE] * 24, ensure_direct=True) is True
            assert server.wait_for_updates(2)

            # Force-drop the client socket to simulate OpenRGB server restart.
            assert server.drop_all_clients() == 1

            # Wait briefly for kernel FIN delivery, then push should detect drop and schedule backoff.
            # On loopback, peer FIN is delivered synchronously or within microseconds; verify clean recovery.
            dropped_detected = False
            for _ in range(3):
                ok = client.push_zone_frame(0, 1, [BLACK] * 24, ensure_direct=True)
                if not ok:
                    dropped_detected = True
                    break
                # Yield a tick if FIN was in flight during first call
            assert dropped_detected is True
            assert client.is_connected is False
            assert client.connection_state == ConnectionState.OFFLINE

            # Advance clock past backoff -> next push reconnects AND re-ensures Direct mode.
            clock.advance(0.6)
            neon = RgbColor.from_hex("#39FF14")
            prior_updates = server.update_count
            assert client.push_zone_frame(0, 1, [neon] * 24, ensure_direct=True) is True
            assert client.is_connected is True
            assert server.wait_for_updates(prior_updates + 1)
            assert server.get_zone_colors(0, 1) == (neon,) * 24
            client.disconnect()

    def test_localhost_only_guard(self) -> None:
        with pytest.raises(ValueError):
            OpenRGBClient(host="192.168.1.50")
        with pytest.raises(ValueError):
            OpenRGBClient(host="0.0.0.0")
        # Localhost variants are permitted:
        c = OpenRGBClient(host="127.0.0.1", port=6742)
        assert c.host == "127.0.0.1"

    def test_corrupt_magic_in_get_controller_count_drops_socket_and_recovers(self) -> None:
        clock = _FakeClock(2000.0)
        port = _find_unused_localhost_port()
        client = OpenRGBClient(
            "127.0.0.1",
            port,
            reconnect_initial_delay=1.0,
            reconnect_max_delay=4.0,
            clock=clock,
        )
        with _FaultyOpenRGBPeer(b"JUNK" + b"\x00" * 12, port=port):
            assert client.connect() is True
            with pytest.raises(OpenRGBProtocolError):
                client.get_controller_count()
            assert client.is_connected is False
            assert client.connection_state == ConnectionState.OFFLINE
            assert client.last_error is not None
            assert client.next_reconnect_at == pytest.approx(2001.0)
            # Still inside backoff window:
            assert client.ensure_connected() is False

        # Healthy server replaces faulty peer on the same port -> clean recovery after backoff.
        with MockOpenRGBServer(port=port):
            clock.advance(1.0)
            assert client.ensure_connected() is True
            assert client.is_connected is True
            assert client.last_error is None
            assert client.get_controller_count() == 1
            client.disconnect()

    def test_truncated_controller_data_drops_socket_and_arms_backoff(self) -> None:
        clock = _FakeClock(3000.0)
        # Valid ORGB header carrying a truncated ControllerData block (declares 200 bytes, sends 20).
        truncated_payload = struct.pack("<II", 200, 0) + b"\x00" * 12
        bad_reply = pack_packet(0, PacketId.REQUEST_CONTROLLER_DATA, truncated_payload)

        with _FaultyOpenRGBPeer(bad_reply) as peer:
            client = OpenRGBClient(
                "127.0.0.1",
                peer.port,
                reconnect_initial_delay=1.5,
                clock=clock,
            )
            assert client.connect() is True
            with pytest.raises(OpenRGBProtocolError):
                client.get_controller_data(0)
            assert client.is_connected is False
            assert client.connection_state == ConnectionState.OFFLINE
            assert client.last_error is not None
            assert client.next_reconnect_at == pytest.approx(3001.5)
            client.disconnect()

    def test_push_zone_frame_corrupt_wire_response_drops_throttles_and_recovers(self) -> None:
        clock = _FakeClock(4000.0)
        port = _find_unused_localhost_port()
        client = OpenRGBClient(
            "127.0.0.1",
            port,
            reconnect_initial_delay=1.0,
            reconnect_max_delay=4.0,
            clock=clock,
        )
        frame = [RgbColor.from_hex("#00D4FF")] * 24

        with _FaultyOpenRGBPeer(b"JUNK" + b"\x00" * 12, port=port) as peer:
            assert client.connect() is True
            # First frame triggers select_direct_mode -> corrupt magic -> drop + backoff.
            assert client.push_zone_frame(0, 1, frame, ensure_direct=True) is False
            assert client.is_connected is False
            assert client.connection_state == ConnectionState.OFFLINE
            assert client.last_error is not None
            assert client.next_reconnect_at == pytest.approx(4001.0)
            assert peer.query_count == 1

            # Subsequent frames within backoff must NOT hammer the poisoned socket.
            for _ in range(4):
                clock.advance(0.1)
                assert client.push_zone_frame(0, 1, frame, ensure_direct=True) is False
            assert peer.query_count == 1
            assert client.is_connected is False
            assert client.connection_state == ConnectionState.OFFLINE

        # Healthy server comes up on same port; advancing past backoff recovers cleanly.
        with MockOpenRGBServer(port=port) as server:
            clock.advance(0.7)
            assert client.push_zone_frame(0, 1, frame, ensure_direct=True) is True
            assert client.is_connected is True
            assert client.connection_state == ConnectionState.CONNECTED
            assert client.last_error is None
            assert server.wait_for_updates(2)
            assert server.get_active_mode(0) == 0
            assert server.get_zone_colors(0, 1) == tuple(frame)
            client.disconnect()

    def test_local_argument_validation_does_not_drop_healthy_socket(self) -> None:
        with MockOpenRGBServer() as server:
            with OpenRGBClient("127.0.0.1", server.port) as client:
                with pytest.raises(ValueError):
                    client.get_controller_data(-1)
                with pytest.raises(TypeError):
                    client.get_controller_data(True)  # type: ignore[arg-type]
                with pytest.raises(ValueError):
                    client.push_zone_frame(-1, 1, [BLACK])
                with pytest.raises(TypeError):
                    client.highlight_range(0, 1, 24, True, 5)  # type: ignore[arg-type]

                # Healthy connection remains completely intact.
                assert client.is_connected is True
                assert client.connection_state == ConnectionState.CONNECTED
                assert client.last_error is None
                assert client.get_controller_count() == 1

    def test_strict_init_and_method_parameter_validation(self) -> None:
        # Constructor rejects bools, non-finite floats, and non-positive timeouts.
        with pytest.raises(TypeError):
            OpenRGBClient(port=True)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            OpenRGBClient(port=False)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            OpenRGBClient(max_protocol_version=True)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            OpenRGBClient(allow_remote=1)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            OpenRGBClient(connect_timeout=0.0)
        with pytest.raises(ValueError):
            OpenRGBClient(connect_timeout=-1.0)
        with pytest.raises(ValueError):
            OpenRGBClient(connect_timeout=math.nan)
        with pytest.raises(ValueError):
            OpenRGBClient(io_timeout=math.inf)
        with pytest.raises(ValueError):
            OpenRGBClient(negotiation_timeout=-0.1)
        with pytest.raises(ValueError):
            OpenRGBClient(reconnect_initial_delay=math.nan)
        with pytest.raises(ValueError):
            OpenRGBClient(reconnect_initial_delay=-0.5)
        with pytest.raises(ValueError):
            OpenRGBClient(reconnect_max_delay=math.inf)
        with pytest.raises(ValueError):
            OpenRGBClient(reconnect_backoff_factor=math.nan)
        with pytest.raises(ValueError):
            OpenRGBClient(reconnect_backoff_factor=0.5)

        client = OpenRGBClient("127.0.0.1", _find_unused_localhost_port())
        mode = ModeData(0, "Direct", 0, 0x08, 0, 0, 0, 0, 0, 0, 1)

        # Reject bool for all integer/flag arguments on public methods.
        with pytest.raises(TypeError):
            client.blackout(0, 1, True)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            client.highlight_range(0, 1, 24, True, 5)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            client.highlight_range(0, 1, 24, 0, True)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            client.highlight_range(0, 1, True, 0, 0)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            client.highlight_indices(True, 1, 24, [0])  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            client.highlight_single_led(0, True, 24, 0)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            client.update_leds(True, [BLACK])  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            client.update_zone_leds(0, True, [BLACK])  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            client.update_single_led(0, True, BLACK)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            client.resize_zone(0, 1, True)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            client.set_custom_mode(True)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            client.update_mode(0, True, mode)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            client.select_direct_mode(True)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            client.ensure_connected(force=1)  # type: ignore[arg-type]

    def test_connect_detects_dead_peer_socket_and_recovers(self) -> None:
        clock = _FakeClock(5000.0)
        with MockOpenRGBServer() as server:
            client = OpenRGBClient(
                "127.0.0.1",
                server.port,
                reconnect_initial_delay=1.0,
                reconnect_max_delay=4.0,
                clock=clock,
            )
            assert client.connect() is True
            assert client.get_controller_count() == 1

            # Peer drops socket while server stays listening -> connect() detects dead socket and reconnects.
            assert server.drop_all_clients() == 1
            assert client.connect() is True
            assert client.is_connected is True
            assert client.get_controller_count() == 1

            # Server stops completely -> connect() detects dead socket, fails cleanly with single-step backoff.
            server.stop()
            assert client.connect() is False
            assert client.is_connected is False
            assert client.connection_state == ConnectionState.OFFLINE
            assert client.last_error is not None
            assert client.next_reconnect_at == pytest.approx(5001.0)
            client.disconnect()
