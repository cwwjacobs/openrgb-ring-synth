"""Unit tests for OpenRGB SDK binary protocol framing and v0..v4 codecs."""

from __future__ import annotations

import struct
import pytest

from openrgb_ring_synth.models import RgbColor
from openrgb_ring_synth.sdk.mock_server import make_default_asus_controller
from openrgb_ring_synth.sdk.protocol import (
    HEADER_SIZE,
    OPENRGB_MAGIC,
    MatrixMap,
    ModeData,
    OpenRGBProtocolError,
    PacketId,
    ZoneData,
    ZoneType,
    decode_controller_data,
    decode_resize_zone_payload,
    decode_update_leds_payload,
    decode_update_mode_payload,
    decode_update_single_led_payload,
    decode_update_zone_leds_payload,
    encode_controller_data,
    encode_resize_zone_payload,
    encode_update_leds_payload,
    encode_update_mode_payload,
    encode_update_single_led_payload,
    encode_update_zone_leds_payload,
    pack_header,
    pack_packet,
    unpack_header,
)


class TestHeaderFraming:
    def test_pack_and_unpack_header(self) -> None:
        raw = pack_header(device_idx=2, packet_id=PacketId.RGBCONTROLLER_UPDATEZONELEDS, data_size=106)
        assert len(raw) == HEADER_SIZE == 16
        assert raw[:4] == OPENRGB_MAGIC
        header = unpack_header(raw)
        assert header.magic == b"ORGB"
        assert header.device_idx == 2
        assert header.packet_id == 1051
        assert header.data_size == 106

        packet = pack_packet(0, PacketId.REQUEST_PROTOCOL_VERSION, struct.pack("<I", 4))
        assert len(packet) == 20
        assert unpack_header(packet[:16]).data_size == 4

    def test_header_rejects_bad_magic_and_wrong_size(self) -> None:
        with pytest.raises(OpenRGBProtocolError):
            unpack_header(b"NOPE" + b"\x00" * 12)
        with pytest.raises(OpenRGBProtocolError):
            unpack_header(b"ORGB\x00\x00")


class TestControllerDataCodecs:
    @pytest.mark.parametrize("protocol_version", [0, 1, 2, 3, 4])
    def test_controller_data_roundtrip_across_protocol_versions(self, protocol_version: int) -> None:
        # Include a matrix-mapped zone as well to verify matrix_map codec.
        matrix_zone = ZoneData(
            index=2,
            name="Mini Matrix",
            zone_type=ZoneType.MATRIX,
            leds_min=4,
            leds_max=4,
            leds_count=4,
            matrix_map=MatrixMap(height=2, width=2, map_indices=(0, 1, 2, 0xFFFFFFFF)),
            segments=(),
        )
        ctrl = make_default_asus_controller(addressable_leds=24, active_mode=1, include_segments=True)
        ctrl = type(ctrl)(
            index=ctrl.index,
            device_type=ctrl.device_type,
            name=ctrl.name,
            vendor=ctrl.vendor,
            description=ctrl.description,
            version=ctrl.version,
            serial=ctrl.serial,
            location=ctrl.location,
            active_mode=ctrl.active_mode,
            modes=ctrl.modes,
            zones=ctrl.zones + (matrix_zone,),
            leds=ctrl.leds,
            colors=tuple(RgbColor(i % 256, (i * 7) % 256, (i * 13) % 256) for i in range(len(ctrl.leds))),
        )

        encoded = encode_controller_data(ctrl, protocol_version=protocol_version)
        declared_size = struct.unpack_from("<I", encoded, 0)[0]
        assert declared_size == len(encoded)

        decoded = decode_controller_data(encoded, index=0, protocol_version=protocol_version)
        assert decoded.name == ctrl.name
        assert decoded.active_mode == ctrl.active_mode
        assert len(decoded.modes) == len(ctrl.modes)
        assert len(decoded.zones) == 3
        assert decoded.zones[2].matrix_map == matrix_zone.matrix_map
        assert decoded.colors == ctrl.colors

        # Protocol version feature gating:
        if protocol_version == 0:
            assert decoded.vendor == ""
        else:
            assert decoded.vendor == "ASUS"

        if protocol_version < 3:
            assert decoded.modes[0].brightness_max == 0
            assert decoded.modes[0].brightness == 0
        else:
            assert decoded.modes[0].brightness_max == 255
            assert decoded.modes[0].brightness == 255

        if protocol_version < 4:
            assert decoded.zones[1].segments == ()
        else:
            assert len(decoded.zones[1].segments) == 2
            assert decoded.zones[1].segments[0].name == "Halo2 Inner"
            assert decoded.zones[1].segments[1].start_idx == 8

    def test_truncated_controller_payload_raises_protocol_error(self) -> None:
        ctrl = make_default_asus_controller(addressable_leds=8)
        encoded = encode_controller_data(ctrl, protocol_version=4)
        with pytest.raises(OpenRGBProtocolError):
            decode_controller_data(encoded[:20], index=0, protocol_version=4)


class TestCommandPayloads:
    def test_update_leds_wire_format(self) -> None:
        colors = [RgbColor(255, 0, 0), RgbColor(0, 255, 0), RgbColor(0, 0, 255)]
        payload = encode_update_leds_payload(colors)
        # data_size (4) + num_colors (2) + 3 * 4 bytes = 18 bytes
        assert len(payload) == 18
        data_size, count = struct.unpack_from("<IH", payload, 0)
        assert data_size == 18
        assert count == 3
        assert decode_update_leds_payload(payload) == tuple(colors)

    def test_update_zone_leds_wire_format(self) -> None:
        colors = [RgbColor(0, 212, 255), RgbColor(57, 255, 20)]
        payload = encode_update_zone_leds_payload(zone_idx=1, colors=colors)
        # data_size (4) + zone_idx (4) + num_colors (2) + 2 * 4 = 18 bytes
        assert len(payload) == 18
        data_size, zone_idx, count = struct.unpack_from("<IIH", payload, 0)
        assert (data_size, zone_idx, count) == (18, 1, 2)
        assert decode_update_zone_leds_payload(payload) == (1, tuple(colors))

    def test_update_single_led_and_resize_zone_wire_format(self) -> None:
        single = encode_update_single_led_payload(led_idx=7, color=RgbColor(10, 20, 30))
        assert len(single) == 8
        assert decode_update_single_led_payload(single) == (7, RgbColor(10, 20, 30))

        resized = encode_resize_zone_payload(zone_idx=1, new_size=24)
        assert len(resized) == 8
        assert decode_resize_zone_payload(resized) == (1, 24)

    @pytest.mark.parametrize("protocol_version", [0, 3, 4])
    def test_update_mode_payload_roundtrip(self, protocol_version: int) -> None:
        mode = ModeData(
            index=0,
            name="Direct",
            value=0,
            flags=0x08,
            speed_min=0,
            speed_max=0,
            colors_min=0,
            colors_max=1,
            speed=0,
            direction=0,
            color_mode=1,
            colors=(RgbColor(0, 212, 255),),
            brightness_min=0,
            brightness_max=255 if protocol_version >= 3 else 0,
            brightness=200 if protocol_version >= 3 else 0,
        )
        payload = encode_update_mode_payload(0, mode, protocol_version=protocol_version)
        decoded_idx, decoded_mode = decode_update_mode_payload(payload, protocol_version=protocol_version)
        assert decoded_idx == 0
        assert decoded_mode == mode
