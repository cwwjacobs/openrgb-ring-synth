"""Standards-compliant OpenRGB SDK binary wire protocol framing & codecs.

Implements the official OpenRGB SDK TCP packet protocol (`ORGB` magic,
little-endian `<4sIII` 16-byte header) across protocol versions 0 through 4
(compatible with OpenRGB 0.5 through 1.1+ via standard protocol negotiation).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum
import struct

from openrgb_ring_synth.models import RgbColor

OPENRGB_MAGIC = b"ORGB"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 6742
HEADER_FORMAT = "<4sIII"
HEADER_SIZE = struct.calcsize(HEADER_FORMAT)
MAX_SUPPORTED_PROTOCOL_VERSION = 4
MAX_PACKET_PAYLOAD_BYTES = 16 * 1024 * 1024  # 16 MiB defensive upper bound


class OpenRGBError(Exception):
    """Base exception for OpenRGB SDK transport and protocol errors."""


class OpenRGBProtocolError(OpenRGBError):
    """Raised when an OpenRGB wire packet is malformed or violates framing."""


class PacketId(IntEnum):
    """OpenRGB SDK packet identifiers from NetworkProtocol.h."""

    REQUEST_CONTROLLER_COUNT = 0
    REQUEST_CONTROLLER_DATA = 1
    REQUEST_PROTOCOL_VERSION = 40
    SET_CLIENT_NAME = 50
    DEVICE_LIST_UPDATED = 100
    RGBCONTROLLER_RESIZEZONE = 1000
    RGBCONTROLLER_UPDATELEDS = 1050
    RGBCONTROLLER_UPDATEZONELEDS = 1051
    RGBCONTROLLER_UPDATESINGLELED = 1052
    RGBCONTROLLER_SETCUSTOMMODE = 1100
    RGBCONTROLLER_UPDATEMODE = 1101
    RGBCONTROLLER_SAVEMODE = 1102


class DeviceType(IntEnum):
    """OpenRGB RGBController device type enum."""

    MOTHERBOARD = 0
    DRAM = 1
    GPU = 2
    COOLER = 3
    LEDSTRIP = 4
    KEYBOARD = 5
    MOUSE = 6
    MOUSEMAT = 7
    HEADSET = 8
    HEADSET_STAND = 9
    GAMEPAD = 10
    LIGHT = 11
    SPEAKER = 12
    VIRTUAL = 13
    STORAGE = 14
    CASE = 15
    MICROPHONE = 16
    ACCESSORY = 17
    KEYPAD = 18
    UNKNOWN = 19


class ZoneType(IntEnum):
    """OpenRGB zone layout type enum."""

    SINGLE = 0
    LINEAR = 1
    MATRIX = 2


@dataclass(frozen=True)
class PacketHeader:
    """Decoded 16-byte OpenRGB SDK packet header."""

    magic: bytes
    device_idx: int
    packet_id: int
    data_size: int


@dataclass(frozen=True)
class SegmentData:
    """Sub-segment inside an OpenRGB zone (protocol version >= 4)."""

    name: str
    segment_type: int
    start_idx: int
    leds_count: int


@dataclass(frozen=True)
class MatrixMap:
    """2D matrix map inside a matrix-type OpenRGB zone."""

    height: int
    width: int
    map_indices: tuple[int, ...]


@dataclass(frozen=True)
class ZoneData:
    """Decoded OpenRGB controller zone descriptor."""

    index: int
    name: str
    zone_type: int
    leds_min: int
    leds_max: int
    leds_count: int
    matrix_map: MatrixMap | None = None
    segments: tuple[SegmentData, ...] = ()


@dataclass(frozen=True)
class ModeData:
    """Decoded OpenRGB controller lighting mode descriptor."""

    index: int
    name: str
    value: int
    flags: int
    speed_min: int
    speed_max: int
    colors_min: int
    colors_max: int
    speed: int
    direction: int
    color_mode: int
    colors: tuple[RgbColor, ...] = ()
    brightness_min: int = 0
    brightness_max: int = 0
    brightness: int = 0


@dataclass(frozen=True)
class LedData:
    """Decoded OpenRGB LED metadata entry."""

    index: int
    name: str
    value: int


@dataclass(frozen=True)
class ControllerData:
    """Decoded OpenRGB `RGBController` snapshot."""

    index: int
    device_type: int
    name: str
    vendor: str
    description: str
    version: str
    serial: str
    location: str
    active_mode: int
    modes: tuple[ModeData, ...]
    zones: tuple[ZoneData, ...]
    leds: tuple[LedData, ...]
    colors: tuple[RgbColor, ...]

    def find_mode_index(self, mode_name: str = "Direct") -> int | None:
        """Return the index of the first mode matching `mode_name` (case-insensitive)."""
        target = mode_name.strip().lower()
        for mode in self.modes:
            if mode.name.strip().lower() == target:
                return mode.index
        return None

    def zone_led_offset(self, zone_index: int) -> int:
        """Compute the starting LED offset of `zone_index` inside controller `colors`."""
        if zone_index < 0 or zone_index >= len(self.zones):
            raise IndexError(
                f"zone_index {zone_index} out of range for controller {self.name!r} ({len(self.zones)} zones)"
            )
        return sum(zone.leds_count for zone in self.zones[:zone_index])


def _validate_protocol_version(protocol_version: int) -> int:
    if isinstance(protocol_version, bool) or not isinstance(protocol_version, int):
        raise OpenRGBProtocolError(f"protocol_version must be int, got {type(protocol_version).__name__}")
    if protocol_version < 0 or protocol_version > MAX_SUPPORTED_PROTOCOL_VERSION:
        raise OpenRGBProtocolError(
            f"Unsupported OpenRGB protocol version {protocol_version}; "
            f"supported range is 0..{MAX_SUPPORTED_PROTOCOL_VERSION}"
        )
    return protocol_version


def _ensure_available(buf: bytes, offset: int, needed: int, context: str) -> None:
    if needed < 0 or offset + needed > len(buf):
        raise OpenRGBProtocolError(
            f"Truncated OpenRGB buffer while reading {context}: "
            f"needed {needed} bytes at offset {offset}, buffer length {len(buf)}"
        )


def pack_header(device_idx: int, packet_id: int, data_size: int) -> bytes:
    """Pack a 16-byte OpenRGB SDK packet header."""
    if device_idx < 0 or packet_id < 0 or data_size < 0:
        raise OpenRGBProtocolError("Header device_idx, packet_id, and data_size must be non-negative")
    return struct.pack(HEADER_FORMAT, OPENRGB_MAGIC, device_idx, packet_id, data_size)


def unpack_header(raw: bytes) -> PacketHeader:
    """Unpack and validate a 16-byte OpenRGB SDK packet header."""
    if len(raw) != HEADER_SIZE:
        raise OpenRGBProtocolError(f"OpenRGB header must be {HEADER_SIZE} bytes, got {len(raw)}")
    magic, device_idx, packet_id, data_size = struct.unpack(HEADER_FORMAT, raw)
    if magic != OPENRGB_MAGIC:
        raise OpenRGBProtocolError(f"Invalid OpenRGB magic {magic!r}; expected {OPENRGB_MAGIC!r}")
    if data_size > MAX_PACKET_PAYLOAD_BYTES:
        raise OpenRGBProtocolError(
            f"OpenRGB packet data_size {data_size} exceeds safety cap {MAX_PACKET_PAYLOAD_BYTES}"
        )
    return PacketHeader(magic=magic, device_idx=device_idx, packet_id=packet_id, data_size=data_size)


def pack_packet(device_idx: int, packet_id: int, payload: bytes = b"") -> bytes:
    """Pack a complete OpenRGB header + payload byte sequence."""
    return pack_header(device_idx, packet_id, len(payload)) + payload


def encode_bstring(text: str) -> bytes:
    """Encode a length-prefixed, null-terminated OpenRGB string (`uint16 len + bytes + NUL`)."""
    encoded = text.encode("utf-8") + b"\x00"
    if len(encoded) > 0xFFFF:
        raise OpenRGBProtocolError(f"Encoded bstring exceeds uint16 limit ({len(encoded)} bytes)")
    return struct.pack("<H", len(encoded)) + encoded


def decode_bstring(buf: bytes, offset: int) -> tuple[str, int]:
    """Decode a length-prefixed, null-terminated OpenRGB string."""
    _ensure_available(buf, offset, 2, "bstring length")
    (length,) = struct.unpack_from("<H", buf, offset)
    offset += 2
    _ensure_available(buf, offset, length, "bstring body")
    raw = buf[offset : offset + length]
    offset += length
    return raw.rstrip(b"\x00").decode("utf-8", errors="replace"), offset


def encode_color(color: RgbColor) -> bytes:
    """Encode an `RgbColor` to OpenRGB's 4-byte `RGBColor` wire format."""
    return color.to_openrgb_bytes()


def decode_color(buf: bytes, offset: int) -> tuple[RgbColor, int]:
    """Decode a 4-byte OpenRGB `RGBColor` at `offset`."""
    _ensure_available(buf, offset, 4, "RGBColor")
    return RgbColor(buf[offset], buf[offset + 1], buf[offset + 2]), offset + 4


def encode_client_name(name: str) -> bytes:
    """Encode the null-terminated client name payload for `SET_CLIENT_NAME` (50)."""
    return name.encode("utf-8") + b"\x00"


def decode_client_name(payload: bytes) -> str:
    """Decode the null-terminated client name payload from `SET_CLIENT_NAME` (50)."""
    return payload.rstrip(b"\x00").decode("utf-8", errors="replace")


def encode_protocol_version(version: int) -> bytes:
    """Encode a uint32 protocol version payload."""
    if version < 0:
        raise OpenRGBProtocolError(f"Protocol version must be non-negative, got {version}")
    return struct.pack("<I", version)


def decode_protocol_version(payload: bytes) -> int:
    """Decode a uint32 protocol version response payload."""
    if len(payload) != 4:
        raise OpenRGBProtocolError(f"Protocol version payload must be 4 bytes, got {len(payload)}")
    (version,) = struct.unpack("<I", payload)
    return version


def decode_controller_count(payload: bytes) -> int:
    """Decode a uint32 controller count response payload."""
    if len(payload) != 4:
        raise OpenRGBProtocolError(f"Controller count payload must be 4 bytes, got {len(payload)}")
    (count,) = struct.unpack("<I", payload)
    return count


def encode_controller_data_request(protocol_version: int) -> bytes:
    """Encode request payload for `REQUEST_CONTROLLER_DATA` (1)."""
    ver = _validate_protocol_version(protocol_version)
    if ver == 0:
        return b""
    return struct.pack("<I", ver)


def encode_mode_data(mode: ModeData, protocol_version: int) -> bytes:
    """Encode a `ModeData` structure matching OpenRGB `protocol_version`."""
    ver = _validate_protocol_version(protocol_version)
    parts: list[bytes] = [
        encode_bstring(mode.name),
        struct.pack("<iIII", mode.value, mode.flags, mode.speed_min, mode.speed_max),
    ]
    if ver >= 3:
        parts.append(struct.pack("<II", mode.brightness_min, mode.brightness_max))
    parts.append(struct.pack("<III", mode.colors_min, mode.colors_max, mode.speed))
    if ver >= 3:
        parts.append(struct.pack("<I", mode.brightness))
    parts.append(struct.pack("<IIH", mode.direction, mode.color_mode, len(mode.colors)))
    for color in mode.colors:
        parts.append(encode_color(color))
    return b"".join(parts)


def decode_mode_data(
    buf: bytes,
    offset: int,
    index: int,
    protocol_version: int,
) -> tuple[ModeData, int]:
    """Decode a `ModeData` structure at `offset` for `protocol_version`."""
    ver = _validate_protocol_version(protocol_version)
    name, offset = decode_bstring(buf, offset)

    _ensure_available(buf, offset, 16, "mode base fields")
    value, flags, speed_min, speed_max = struct.unpack_from("<iIII", buf, offset)
    offset += 16

    brightness_min = 0
    brightness_max = 0
    if ver >= 3:
        _ensure_available(buf, offset, 8, "mode brightness min/max")
        brightness_min, brightness_max = struct.unpack_from("<II", buf, offset)
        offset += 8

    _ensure_available(buf, offset, 12, "mode color bounds and speed")
    colors_min, colors_max, speed = struct.unpack_from("<III", buf, offset)
    offset += 12

    brightness = 0
    if ver >= 3:
        _ensure_available(buf, offset, 4, "mode brightness")
        (brightness,) = struct.unpack_from("<I", buf, offset)
        offset += 4

    _ensure_available(buf, offset, 10, "mode direction/color_mode/num_colors")
    direction, color_mode, num_colors = struct.unpack_from("<IIH", buf, offset)
    offset += 10

    colors: list[RgbColor] = []
    for _ in range(num_colors):
        color, offset = decode_color(buf, offset)
        colors.append(color)

    return (
        ModeData(
            index=index,
            name=name,
            value=value,
            flags=flags,
            speed_min=speed_min,
            speed_max=speed_max,
            colors_min=colors_min,
            colors_max=colors_max,
            speed=speed,
            direction=direction,
            color_mode=color_mode,
            colors=tuple(colors),
            brightness_min=brightness_min,
            brightness_max=brightness_max,
            brightness=brightness,
        ),
        offset,
    )


def encode_update_mode_payload(mode_idx: int, mode: ModeData, protocol_version: int) -> bytes:
    """Encode payload for `RGBCONTROLLER_UPDATEMODE` (1101)."""
    body = struct.pack("<i", mode_idx) + encode_mode_data(mode, protocol_version)
    data_size = 4 + len(body)
    return struct.pack("<I", data_size) + body


def decode_update_mode_payload(payload: bytes, protocol_version: int) -> tuple[int, ModeData]:
    """Decode payload for `RGBCONTROLLER_UPDATEMODE` (1101)."""
    _ensure_available(payload, 0, 8, "UpdateMode header")
    data_size, mode_idx = struct.unpack_from("<Ii", payload, 0)
    if data_size != len(payload):
        raise OpenRGBProtocolError(
            f"UpdateMode data_size mismatch: declared {data_size}, actual {len(payload)}"
        )
    mode, end_offset = decode_mode_data(payload, 8, index=mode_idx, protocol_version=protocol_version)
    if end_offset != len(payload):
        raise OpenRGBProtocolError(
            f"UpdateMode payload trailing bytes: parsed {end_offset} of {len(payload)}"
        )
    return mode_idx, mode


def encode_controller_data(controller: ControllerData, protocol_version: int) -> bytes:
    """Encode a `ControllerData` response payload for `protocol_version`."""
    ver = _validate_protocol_version(protocol_version)
    parts: list[bytes] = [
        struct.pack("<i", controller.device_type),
        encode_bstring(controller.name),
    ]
    if ver >= 1:
        parts.append(encode_bstring(controller.vendor))
    parts.extend(
        [
            encode_bstring(controller.description),
            encode_bstring(controller.version),
            encode_bstring(controller.serial),
            encode_bstring(controller.location),
            struct.pack("<Hi", len(controller.modes), controller.active_mode),
        ]
    )
    for mode in controller.modes:
        parts.append(encode_mode_data(mode, ver))

    parts.append(struct.pack("<H", len(controller.zones)))
    for zone in controller.zones:
        parts.append(encode_bstring(zone.name))
        parts.append(
            struct.pack(
                "<iIII",
                zone.zone_type,
                zone.leds_min,
                zone.leds_max,
                zone.leds_count,
            )
        )
        if zone.matrix_map is None:
            parts.append(struct.pack("<H", 0))
        else:
            matrix_body = struct.pack(
                f"<II{len(zone.matrix_map.map_indices)}I",
                zone.matrix_map.height,
                zone.matrix_map.width,
                *zone.matrix_map.map_indices,
            )
            parts.append(struct.pack("<H", len(matrix_body)) + matrix_body)
        if ver >= 4:
            parts.append(struct.pack("<H", len(zone.segments)))
            for seg in zone.segments:
                parts.append(encode_bstring(seg.name))
                parts.append(struct.pack("<iII", seg.segment_type, seg.start_idx, seg.leds_count))

    parts.append(struct.pack("<H", len(controller.leds)))
    for led in controller.leds:
        parts.append(encode_bstring(led.name))
        parts.append(struct.pack("<I", led.value))

    parts.append(struct.pack("<H", len(controller.colors)))
    for color in controller.colors:
        parts.append(encode_color(color))

    body = b"".join(parts)
    data_size = 4 + len(body)
    return struct.pack("<I", data_size) + body


def decode_controller_data(payload: bytes, index: int, protocol_version: int) -> ControllerData:
    """Decode a `ControllerData` payload returned by `REQUEST_CONTROLLER_DATA` (1)."""
    ver = _validate_protocol_version(protocol_version)
    _ensure_available(payload, 0, 8, "ControllerData header")
    data_size, device_type = struct.unpack_from("<Ii", payload, 0)
    if data_size < 8 or data_size > len(payload):
        raise OpenRGBProtocolError(
            f"Invalid ControllerData data_size {data_size} for payload length {len(payload)}"
        )
    buf = payload[:data_size]
    offset = 8

    name, offset = decode_bstring(buf, offset)
    vendor = ""
    if ver >= 1:
        vendor, offset = decode_bstring(buf, offset)
    description, offset = decode_bstring(buf, offset)
    version, offset = decode_bstring(buf, offset)
    serial, offset = decode_bstring(buf, offset)
    location, offset = decode_bstring(buf, offset)

    _ensure_available(buf, offset, 6, "num_modes/active_mode")
    num_modes, active_mode = struct.unpack_from("<Hi", buf, offset)
    offset += 6

    modes: list[ModeData] = []
    for mode_idx in range(num_modes):
        mode, offset = decode_mode_data(buf, offset, index=mode_idx, protocol_version=ver)
        modes.append(mode)

    _ensure_available(buf, offset, 2, "num_zones")
    (num_zones,) = struct.unpack_from("<H", buf, offset)
    offset += 2

    zones: list[ZoneData] = []
    for zone_idx in range(num_zones):
        zone_name, offset = decode_bstring(buf, offset)
        _ensure_available(buf, offset, 18, "zone metadata")
        zone_type, leds_min, leds_max, leds_count, matrix_len = struct.unpack_from(
            "<iIIIH", buf, offset
        )
        offset += 18

        matrix_map: MatrixMap | None = None
        if matrix_len > 0:
            _ensure_available(buf, offset, matrix_len, "zone matrix map")
            if matrix_len < 8:
                raise OpenRGBProtocolError(
                    f"Invalid zone matrix_len {matrix_len}; expected 0 or >= 8"
                )
            height, width = struct.unpack_from("<II", buf, offset)
            cell_count = height * width
            if 8 + cell_count * 4 > matrix_len:
                raise OpenRGBProtocolError(
                    f"Matrix map dimensions {height}x{width} exceed matrix_len {matrix_len}"
                )
            grid = struct.unpack_from(f"<{cell_count}I", buf, offset + 8)
            matrix_map = MatrixMap(height=height, width=width, map_indices=tuple(grid))
            offset += matrix_len

        segments: list[SegmentData] = []
        if ver >= 4:
            _ensure_available(buf, offset, 2, "zone num_segments")
            (num_segments,) = struct.unpack_from("<H", buf, offset)
            offset += 2
            for _ in range(num_segments):
                seg_name, offset = decode_bstring(buf, offset)
                _ensure_available(buf, offset, 12, "segment fields")
                seg_type, start_idx, seg_leds_count = struct.unpack_from("<iII", buf, offset)
                offset += 12
                segments.append(
                    SegmentData(
                        name=seg_name,
                        segment_type=seg_type,
                        start_idx=start_idx,
                        leds_count=seg_leds_count,
                    )
                )

        zones.append(
            ZoneData(
                index=zone_idx,
                name=zone_name,
                zone_type=zone_type,
                leds_min=leds_min,
                leds_max=leds_max,
                leds_count=leds_count,
                matrix_map=matrix_map,
                segments=tuple(segments),
            )
        )

    _ensure_available(buf, offset, 2, "num_leds")
    (num_leds,) = struct.unpack_from("<H", buf, offset)
    offset += 2

    leds: list[LedData] = []
    for led_idx in range(num_leds):
        led_name, offset = decode_bstring(buf, offset)
        _ensure_available(buf, offset, 4, "led value")
        (led_value,) = struct.unpack_from("<I", buf, offset)
        offset += 4
        leds.append(LedData(index=led_idx, name=led_name, value=led_value))

    _ensure_available(buf, offset, 2, "num_colors")
    (num_colors,) = struct.unpack_from("<H", buf, offset)
    offset += 2

    colors: list[RgbColor] = []
    for _ in range(num_colors):
        color, offset = decode_color(buf, offset)
        colors.append(color)

    return ControllerData(
        index=index,
        device_type=device_type,
        name=name,
        vendor=vendor,
        description=description,
        version=version,
        serial=serial,
        location=location,
        active_mode=active_mode,
        modes=tuple(modes),
        zones=tuple(zones),
        leds=tuple(leds),
        colors=tuple(colors),
    )


def encode_update_leds_payload(colors: Sequence[RgbColor]) -> bytes:
    """Encode payload for `RGBCONTROLLER_UPDATELEDS` (1050)."""
    count = len(colors)
    if count > 0xFFFF:
        raise OpenRGBProtocolError(f"UpdateLEDs color count {count} exceeds uint16 limit")
    color_bytes = b"".join(encode_color(c) for c in colors)
    data_size = 4 + 2 + len(color_bytes)
    return struct.pack("<IH", data_size, count) + color_bytes


def decode_update_leds_payload(payload: bytes) -> tuple[RgbColor, ...]:
    """Decode payload for `RGBCONTROLLER_UPDATELEDS` (1050)."""
    _ensure_available(payload, 0, 6, "UpdateLEDs header")
    data_size, count = struct.unpack_from("<IH", payload, 0)
    expected = 6 + count * 4
    if data_size != len(payload) or len(payload) != expected:
        raise OpenRGBProtocolError(
            f"UpdateLEDs payload length mismatch: declared {data_size}, actual {len(payload)}, expected {expected}"
        )
    colors: list[RgbColor] = []
    offset = 6
    for _ in range(count):
        color, offset = decode_color(payload, offset)
        colors.append(color)
    return tuple(colors)


def encode_update_zone_leds_payload(zone_idx: int, colors: Sequence[RgbColor]) -> bytes:
    """Encode payload for `RGBCONTROLLER_UPDATEZONELEDS` (1051)."""
    if zone_idx < 0:
        raise OpenRGBProtocolError(f"zone_idx must be non-negative, got {zone_idx}")
    count = len(colors)
    if count > 0xFFFF:
        raise OpenRGBProtocolError(f"UpdateZoneLEDs color count {count} exceeds uint16 limit")
    color_bytes = b"".join(encode_color(c) for c in colors)
    data_size = 4 + 4 + 2 + len(color_bytes)
    return struct.pack("<IIH", data_size, zone_idx, count) + color_bytes


def decode_update_zone_leds_payload(payload: bytes) -> tuple[int, tuple[RgbColor, ...]]:
    """Decode payload for `RGBCONTROLLER_UPDATEZONELEDS` (1051)."""
    _ensure_available(payload, 0, 10, "UpdateZoneLEDs header")
    data_size, zone_idx, count = struct.unpack_from("<IIH", payload, 0)
    expected = 10 + count * 4
    if data_size != len(payload) or len(payload) != expected:
        raise OpenRGBProtocolError(
            f"UpdateZoneLEDs payload length mismatch: declared {data_size}, actual {len(payload)}, expected {expected}"
        )
    colors: list[RgbColor] = []
    offset = 10
    for _ in range(count):
        color, offset = decode_color(payload, offset)
        colors.append(color)
    return zone_idx, tuple(colors)


def encode_update_single_led_payload(led_idx: int, color: RgbColor) -> bytes:
    """Encode 8-byte payload for `RGBCONTROLLER_UPDATESINGLELED` (1052)."""
    if led_idx < 0:
        raise OpenRGBProtocolError(f"led_idx must be non-negative, got {led_idx}")
    return struct.pack("<i", led_idx) + encode_color(color)


def decode_update_single_led_payload(payload: bytes) -> tuple[int, RgbColor]:
    """Decode 8-byte payload for `RGBCONTROLLER_UPDATESINGLELED` (1052)."""
    if len(payload) != 8:
        raise OpenRGBProtocolError(f"UpdateSingleLED payload must be 8 bytes, got {len(payload)}")
    (led_idx,) = struct.unpack_from("<i", payload, 0)
    color, _ = decode_color(payload, 4)
    return led_idx, color


def encode_resize_zone_payload(zone_idx: int, new_size: int) -> bytes:
    """Encode 8-byte payload for `RGBCONTROLLER_RESIZEZONE` (1000)."""
    if zone_idx < 0 or new_size < 0:
        raise OpenRGBProtocolError("zone_idx and new_size must be non-negative")
    return struct.pack("<ii", zone_idx, new_size)


def decode_resize_zone_payload(payload: bytes) -> tuple[int, int]:
    """Decode 8-byte payload for `RGBCONTROLLER_RESIZEZONE` (1000)."""
    if len(payload) != 8:
        raise OpenRGBProtocolError(f"ResizeZone payload must be 8 bytes, got {len(payload)}")
    return struct.unpack("<ii", payload)
