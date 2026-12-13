"""Reusable localhost TCP mock OpenRGB SDK Server for deterministic real-socket testing."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
import socket
import struct
import threading
import time

from openrgb_ring_synth.models import BLACK, RgbColor
from openrgb_ring_synth.sdk.protocol import (
    DEFAULT_HOST,
    HEADER_SIZE,
    MAX_SUPPORTED_PROTOCOL_VERSION,
    ControllerData,
    DeviceType,
    LedData,
    ModeData,
    OpenRGBProtocolError,
    PacketHeader,
    PacketId,
    SegmentData,
    ZoneData,
    ZoneType,
    decode_client_name,
    decode_protocol_version,
    decode_resize_zone_payload,
    decode_update_leds_payload,
    decode_update_mode_payload,
    decode_update_single_led_payload,
    decode_update_zone_leds_payload,
    encode_controller_data,
    encode_protocol_version,
    pack_packet,
    unpack_header,
)


@dataclass(frozen=True)
class RecordedPacket:
    """Lightweight audit record of a packet processed by `MockOpenRGBServer`."""

    device_idx: int
    packet_id: int
    payload_len: int


def make_default_asus_controller(
    *,
    index: int = 0,
    addressable_leds: int = 24,
    active_mode: int = 1,
    include_segments: bool = True,
) -> ControllerData:
    """Create a realistic simulated ASUS PRIME B550M-A WIFI II OpenRGB controller."""
    mainboard_leds = 2
    total_leds = mainboard_leds + addressable_leds

    modes = (
        ModeData(
            index=0,
            name="Direct",
            value=0,
            flags=0x08,
            speed_min=0,
            speed_max=0,
            colors_min=0,
            colors_max=0,
            speed=0,
            direction=0,
            color_mode=1,
            colors=(),
            brightness_min=0,
            brightness_max=255,
            brightness=255,
        ),
        ModeData(
            index=1,
            name="Static",
            value=1,
            flags=0x08,
            speed_min=0,
            speed_max=0,
            colors_min=0,
            colors_max=0,
            speed=0,
            direction=0,
            color_mode=1,
            colors=(),
            brightness_min=0,
            brightness_max=255,
            brightness=255,
        ),
        ModeData(
            index=2,
            name="Breathing",
            value=2,
            flags=0x09,
            speed_min=0,
            speed_max=100,
            colors_min=0,
            colors_max=0,
            speed=50,
            direction=0,
            color_mode=1,
            colors=(),
            brightness_min=0,
            brightness_max=255,
            brightness=255,
        ),
        ModeData(
            index=3,
            name="Rainbow",
            value=3,
            flags=0x01,
            speed_min=0,
            speed_max=100,
            colors_min=0,
            colors_max=0,
            speed=50,
            direction=0,
            color_mode=2,
            colors=(),
            brightness_min=0,
            brightness_max=255,
            brightness=255,
        ),
    )

    segments: tuple[SegmentData, ...] = ()
    if include_segments and addressable_leds >= 24:
        segments = (
            SegmentData(name="Halo2 Inner", segment_type=ZoneType.LINEAR, start_idx=0, leds_count=8),
            SegmentData(name="Halo2 Outer", segment_type=ZoneType.LINEAR, start_idx=8, leds_count=16),
        )

    zones = (
        ZoneData(
            index=0,
            name="Aura Mainboard",
            zone_type=ZoneType.LINEAR,
            leds_min=mainboard_leds,
            leds_max=mainboard_leds,
            leds_count=mainboard_leds,
        ),
        ZoneData(
            index=1,
            name="Addressable RGB Header 1",
            zone_type=ZoneType.LINEAR,
            leds_min=0,
            leds_max=500,
            leds_count=addressable_leds,
            segments=segments,
        ),
    )

    leds = tuple(
        [LedData(index=i, name=f"Mainboard LED {i}", value=i) for i in range(mainboard_leds)]
        + [
            LedData(index=mainboard_leds + i, name=f"ARGB Header 1 LED {i}", value=mainboard_leds + i)
            for i in range(addressable_leds)
        ]
    )
    colors = tuple(BLACK for _ in range(total_leds))

    return ControllerData(
        index=index,
        device_type=DeviceType.MOTHERBOARD,
        name="ASUS PRIME B550M-A WIFI II",
        vendor="ASUS",
        description="ASUS Aura USB Mainboard Device",
        version="AULA3-AR42-0222",
        serial="00000000",
        location="HID: /dev/hidraw0",
        active_mode=active_mode,
        modes=modes,
        zones=zones,
        leds=leds,
        colors=colors,
    )


class MockOpenRGBServer:
    """In-process localhost TCP mock OpenRGB SDK Server (`127.0.0.1`)."""

    def __init__(
        self,
        *,
        host: str = DEFAULT_HOST,
        port: int = 0,
        controllers: Sequence[ControllerData] | None = None,
        protocol_version: int = MAX_SUPPORTED_PROTOCOL_VERSION,
        ignore_protocol_version: bool = False,
    ) -> None:
        if host not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError(f"MockOpenRGBServer binds strictly to localhost, got {host!r}")
        self.host = host
        self._requested_port = port
        self._bound_port = port
        self.protocol_version = protocol_version
        self.ignore_protocol_version = ignore_protocol_version

        self._lock = threading.RLock()
        self._update_cond = threading.Condition(self._lock)
        self._controllers: list[ControllerData] = (
            list(controllers) if controllers is not None else [make_default_asus_controller()]
        )
        self._client_names: list[str] = []
        self._received_packets: list[RecordedPacket] = []
        self._mode_updates: list[tuple[int, int, ModeData]] = []
        self._custom_mode_calls: list[int] = []
        self._update_count: int = 0

        self._listen_sock: socket.socket | None = None
        self._running = False
        self._accept_thread: threading.Thread | None = None
        self._client_threads: list[threading.Thread] = []
        self._client_sockets: set[socket.socket] = set()

    @property
    def port(self) -> int:
        return self._bound_port

    @property
    def address(self) -> tuple[str, int]:
        return (self.host, self._bound_port)

    @property
    def client_names(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(self._client_names)

    @property
    def received_packets(self) -> tuple[RecordedPacket, ...]:
        with self._lock:
            return tuple(self._received_packets)

    @property
    def mode_updates(self) -> tuple[tuple[int, int, ModeData], ...]:
        with self._lock:
            return tuple(self._mode_updates)

    @property
    def custom_mode_calls(self) -> tuple[int, ...]:
        with self._lock:
            return tuple(self._custom_mode_calls)

    @property
    def update_count(self) -> int:
        with self._lock:
            return self._update_count

    def __enter__(self) -> MockOpenRGBServer:
        self.start()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.stop()

    def start(self) -> None:
        """Bind and start accepting TCP connections on localhost."""
        with self._lock:
            if self._running:
                return
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((self.host, self._requested_port))
            sock.listen(16)
            sock.settimeout(0.05)
            self._listen_sock = sock
            self._bound_port = sock.getsockname()[1]
            self._running = True
            self._accept_thread = threading.Thread(
                target=self._accept_loop,
                name=f"mock-openrgb-{self._bound_port}",
                daemon=True,
            )
            self._accept_thread.start()

    def stop(self) -> None:
        """Stop listening and close all connected client sockets cleanly."""
        with self._lock:
            if not self._running:
                return
            self._running = False
            listen_sock = self._listen_sock
            self._listen_sock = None
            client_socks = list(self._client_sockets)
            self._client_sockets.clear()
            accept_thread = self._accept_thread
            self._accept_thread = None
            client_threads = list(self._client_threads)
            self._client_threads.clear()

        if listen_sock is not None:
            try:
                listen_sock.close()
            except OSError:
                pass
        for conn in client_socks:
            self._shutdown_and_close(conn)
        if accept_thread is not None and accept_thread.is_alive():
            accept_thread.join(timeout=2.0)
        for thread in client_threads:
            if thread.is_alive():
                thread.join(timeout=2.0)

    def drop_all_clients(self) -> int:
        """Force-close all active client TCP sockets to simulate a server restart/drop."""
        with self._lock:
            conns = list(self._client_sockets)
            self._client_sockets.clear()
        for conn in conns:
            self._shutdown_and_close(conn)
        return len(conns)

    def push_device_list_updated(self) -> int:
        """Broadcast an unsolicited `DEVICE_LIST_UPDATED` (100) packet to connected clients."""
        pkt = pack_packet(0, PacketId.DEVICE_LIST_UPDATED)
        sent = 0
        with self._lock:
            conns = list(self._client_sockets)
        for conn in conns:
            try:
                conn.sendall(pkt)
                sent += 1
            except OSError:
                pass
        return sent

    def get_controller(self, device_idx: int) -> ControllerData:
        with self._lock:
            return self._controllers[device_idx]

    def get_controller_colors(self, device_idx: int) -> tuple[RgbColor, ...]:
        with self._lock:
            return self._controllers[device_idx].colors

    def get_zone_colors(self, device_idx: int, zone_idx: int) -> tuple[RgbColor, ...]:
        with self._lock:
            ctrl = self._controllers[device_idx]
            offset = ctrl.zone_led_offset(zone_idx)
            count = ctrl.zones[zone_idx].leds_count
            return ctrl.colors[offset : offset + count]

    def get_active_mode(self, device_idx: int) -> int:
        with self._lock:
            return self._controllers[device_idx].active_mode

    def wait_for_updates(self, min_count: int, timeout: float = 2.0) -> bool:
        """Block until `update_count >= min_count` or `timeout` seconds elapse."""
        deadline = time.monotonic() + timeout
        with self._update_cond:
            while self._update_count < min_count:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._update_cond.wait(timeout=remaining)
            return True

    @staticmethod
    def _shutdown_and_close(conn: socket.socket) -> None:
        try:
            conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            conn.close()
        except OSError:
            pass

    def _accept_loop(self) -> None:
        while True:
            with self._lock:
                if not self._running or self._listen_sock is None:
                    return
                listen_sock = self._listen_sock
            try:
                conn, _addr = listen_sock.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            conn.settimeout(0.2)
            with self._lock:
                if not self._running:
                    self._shutdown_and_close(conn)
                    return
                self._client_sockets.add(conn)
                thread = threading.Thread(
                    target=self._handle_client,
                    args=(conn,),
                    name=f"mock-openrgb-client-{self._bound_port}",
                    daemon=True,
                )
                self._client_threads.append(thread)
                thread.start()

    def _recv_exact(self, conn: socket.socket, length: int) -> bytes | None:
        if length == 0:
            return b""
        chunks: list[bytes] = []
        remaining = length
        while remaining > 0:
            with self._lock:
                if not self._running:
                    return None
            try:
                chunk = conn.recv(remaining)
            except TimeoutError:
                continue
            except OSError:
                return None
            if not chunk:
                return None
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def _handle_client(self, conn: socket.socket) -> None:
        client_protocol = 0
        try:
            while True:
                raw_header = self._recv_exact(conn, HEADER_SIZE)
                if raw_header is None:
                    return
                header = unpack_header(raw_header)
                payload = self._recv_exact(conn, header.data_size)
                if payload is None:
                    return
                client_protocol = self._dispatch(conn, header, payload, client_protocol)
        except (OSError, OpenRGBProtocolError):
            return
        finally:
            with self._lock:
                self._client_sockets.discard(conn)
            self._shutdown_and_close(conn)

    def _dispatch(
        self,
        conn: socket.socket,
        header: PacketHeader,
        payload: bytes,
        client_protocol: int,
    ) -> int:
        with self._lock:
            self._received_packets.append(
                RecordedPacket(
                    device_idx=header.device_idx,
                    packet_id=header.packet_id,
                    payload_len=len(payload),
                )
            )

        pkt_id = header.packet_id

        if pkt_id == PacketId.REQUEST_PROTOCOL_VERSION:
            if self.ignore_protocol_version:
                return 0
            requested = decode_protocol_version(payload) if payload else 0
            negotiated = min(requested, self.protocol_version)
            reply = pack_packet(
                0,
                PacketId.REQUEST_PROTOCOL_VERSION,
                encode_protocol_version(self.protocol_version),
            )
            conn.sendall(reply)
            return negotiated

        if pkt_id == PacketId.SET_CLIENT_NAME:
            with self._lock:
                self._client_names.append(decode_client_name(payload))
            return client_protocol

        if pkt_id == PacketId.REQUEST_CONTROLLER_COUNT:
            with self._lock:
                count = len(self._controllers)
            conn.sendall(pack_packet(0, PacketId.REQUEST_CONTROLLER_COUNT, struct.pack("<I", count)))
            return client_protocol

        if pkt_id == PacketId.REQUEST_CONTROLLER_DATA:
            req_ver = decode_protocol_version(payload) if len(payload) == 4 else client_protocol
            encode_ver = min(req_ver, self.protocol_version)
            with self._lock:
                ctrl = self._controllers[header.device_idx]
            encoded = encode_controller_data(ctrl, protocol_version=encode_ver)
            conn.sendall(pack_packet(header.device_idx, PacketId.REQUEST_CONTROLLER_DATA, encoded))
            return client_protocol

        if pkt_id == PacketId.RGBCONTROLLER_UPDATELEDS:
            colors = decode_update_leds_payload(payload)
            with self._update_cond:
                ctrl = self._controllers[header.device_idx]
                updated = list(ctrl.colors)
                limit = min(len(updated), len(colors))
                updated[:limit] = colors[:limit]
                self._controllers[header.device_idx] = replace(ctrl, colors=tuple(updated))
                self._update_count += 1
                self._update_cond.notify_all()
            return client_protocol

        if pkt_id == PacketId.RGBCONTROLLER_UPDATEZONELEDS:
            zone_idx, colors = decode_update_zone_leds_payload(payload)
            with self._update_cond:
                ctrl = self._controllers[header.device_idx]
                offset = ctrl.zone_led_offset(zone_idx)
                zone_len = ctrl.zones[zone_idx].leds_count
                updated = list(ctrl.colors)
                limit = min(zone_len, len(colors))
                updated[offset : offset + limit] = colors[:limit]
                self._controllers[header.device_idx] = replace(ctrl, colors=tuple(updated))
                self._update_count += 1
                self._update_cond.notify_all()
            return client_protocol

        if pkt_id == PacketId.RGBCONTROLLER_UPDATESINGLELED:
            led_idx, color = decode_update_single_led_payload(payload)
            with self._update_cond:
                ctrl = self._controllers[header.device_idx]
                updated = list(ctrl.colors)
                if 0 <= led_idx < len(updated):
                    updated[led_idx] = color
                self._controllers[header.device_idx] = replace(ctrl, colors=tuple(updated))
                self._update_count += 1
                self._update_cond.notify_all()
            return client_protocol

        if pkt_id == PacketId.RGBCONTROLLER_RESIZEZONE:
            zone_idx, new_size = decode_resize_zone_payload(payload)
            with self._update_cond:
                ctrl = self._controllers[header.device_idx]
                zones = list(ctrl.zones)
                old_zone = zones[zone_idx]
                zones[zone_idx] = replace(old_zone, leds_count=new_size)
                total = sum(z.leds_count for z in zones)
                new_leds = tuple(LedData(index=i, name=f"LED {i}", value=i) for i in range(total))
                new_colors = list(ctrl.colors[:total])
                if len(new_colors) < total:
                    new_colors.extend([BLACK] * (total - len(new_colors)))
                self._controllers[header.device_idx] = replace(
                    ctrl,
                    zones=tuple(zones),
                    leds=new_leds,
                    colors=tuple(new_colors),
                )
                self._update_count += 1
                self._update_cond.notify_all()
            return client_protocol

        if pkt_id == PacketId.RGBCONTROLLER_SETCUSTOMMODE:
            with self._update_cond:
                ctrl = self._controllers[header.device_idx]
                direct_idx = ctrl.find_mode_index("Direct")
                next_mode = direct_idx if direct_idx is not None else 0
                self._controllers[header.device_idx] = replace(ctrl, active_mode=next_mode)
                self._custom_mode_calls.append(header.device_idx)
                self._update_count += 1
                self._update_cond.notify_all()
            return client_protocol

        if pkt_id == PacketId.RGBCONTROLLER_UPDATEMODE:
            mode_idx, mode = decode_update_mode_payload(payload, protocol_version=client_protocol)
            with self._update_cond:
                ctrl = self._controllers[header.device_idx]
                modes = list(ctrl.modes)
                if 0 <= mode_idx < len(modes):
                    modes[mode_idx] = mode
                self._controllers[header.device_idx] = replace(
                    ctrl,
                    active_mode=mode_idx,
                    modes=tuple(modes),
                )
                self._mode_updates.append((header.device_idx, mode_idx, mode))
                self._update_count += 1
                self._update_cond.notify_all()
            return client_protocol

        return client_protocol
