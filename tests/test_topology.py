"""Unit tests for circular ring wrap-around math, zone resolution, and atomic topology persistence."""

from __future__ import annotations

import math
from pathlib import Path
import pytest

from openrgb_ring_synth.models import RingZone, Topology
from openrgb_ring_synth.topology import (
    angular_distance,
    create_default_halo2_topology,
    create_multi_halo2_topology,
    led_angle,
    led_at_angle,
    load_or_create_topology,
    load_topology,
    logical_order,
    resolve_index,
    resolve_zone_leds,
    resolve_zone_rings,
    ring_positions,
    save_topology,
    signed_circular_delta,
    trailing_distance,
)


class TestCircularRingGeometry:
    def test_logical_order_forward_reverse_and_start_offset(self) -> None:
        base = RingZone(id="r", name="R", led_indices=(10, 11, 12, 13), is_ring=True)
        assert logical_order(base) == (10, 11, 12, 13)

        rotated = RingZone(
            id="r", name="R", led_indices=(10, 11, 12, 13), is_ring=True, start_offset=1
        )
        assert logical_order(rotated) == (11, 12, 13, 10)

        # Reversing preserves the same 12-o'clock anchor (index 1 -> LED 11) and steps CCW.
        rotated_rev = RingZone(
            id="r",
            name="R",
            led_indices=(10, 11, 12, 13),
            is_ring=True,
            start_offset=1,
            reverse=True,
        )
        assert logical_order(rotated_rev) == (11, 10, 13, 12)

        # Negative and large start offsets wrap cleanly modulo ring length.
        neg_offset = RingZone(
            id="r", name="R", led_indices=(10, 11, 12, 13), is_ring=True, start_offset=-1
        )
        assert logical_order(neg_offset) == (13, 10, 11, 12)
        large_offset = RingZone(
            id="r", name="R", led_indices=(10, 11, 12, 13), is_ring=True, start_offset=9
        )
        assert logical_order(large_offset) == (11, 12, 13, 10)

    def test_resolve_index_wraps_seamlessly(self) -> None:
        ring = RingZone(
            id="outer",
            name="Outer",
            led_indices=tuple(range(8, 24)),
            is_ring=True,
            start_offset=3,
        )
        assert resolve_index(ring, 0) == 11
        assert resolve_index(ring, 16) == 11
        assert resolve_index(ring, -1) == 10
        assert resolve_index(ring, -16) == 11
        assert resolve_index(ring, 35) == resolve_index(ring, 3)

    def test_normalized_angle_lookup_and_positions(self) -> None:
        ring = RingZone(id="inner", name="Inner", led_indices=(0, 1, 2, 3, 4, 5, 6, 7), is_ring=True)
        assert led_at_angle(ring, 0.0) == 0
        assert led_at_angle(ring, 0.25) == 2
        assert led_at_angle(ring, 0.5) == 4
        assert led_at_angle(ring, 0.9999) == 7
        assert led_at_angle(ring, 1.0) == 0
        assert led_at_angle(ring, 2.25) == 2
        assert led_at_angle(ring, -0.25) == 6
        # Guard tiny negative float rounding (-1e-17 % 1.0 == 1.0 in Python).
        assert led_at_angle(ring, -1e-17) == 0

        assert led_angle(ring, 0) == pytest.approx(0.0)
        assert led_angle(ring, 4) == pytest.approx(0.5)
        assert led_angle(ring, -2) == pytest.approx(0.75)

        positions = ring_positions(ring)
        assert len(positions) == 8
        assert positions[0] == (0, 0.0)
        assert positions[4] == (4, 0.5)

    def test_circular_distances_and_comet_trailing_across_seam(self) -> None:
        ring = RingZone(id="outer", name="Outer", led_indices=tuple(range(16)), is_ring=True)
        # Across 0 <-> 15 seam:
        assert angular_distance(ring, 0.5, 15.5) == pytest.approx(1.0)
        assert angular_distance(ring, 1.0, 14.0) == pytest.approx(3.0)
        assert signed_circular_delta(ring, 0.5, 15.5) == pytest.approx(1.0)
        assert signed_circular_delta(ring, 15.5, 0.5) == pytest.approx(-1.0)

        # Comet head at 1.0 moving forward (+1): LED 15 is 2.0 LEDs behind the head.
        assert trailing_distance(ring, led_pos=15.0, head_pos=1.0, direction=1) == pytest.approx(2.0)
        assert trailing_distance(ring, led_pos=1.0, head_pos=1.0, direction=1) == pytest.approx(0.0)
        # Comet head at 15.0 moving backward (-1): LED 1 is 2.0 LEDs behind the head.
        assert trailing_distance(ring, led_pos=1.0, head_pos=15.0, direction=-1) == pytest.approx(2.0)

    def test_linear_zone_does_not_wrap(self) -> None:
        strip = RingZone(
            id="strip",
            name="Front Strip",
            led_indices=(24, 25, 26, 27),
            is_ring=False,
            reverse=True,
        )
        assert logical_order(strip) == (27, 26, 25, 24)
        assert resolve_index(strip, 0) == 27
        assert resolve_index(strip, 3) == 24
        assert resolve_index(strip, -1) is None
        assert resolve_index(strip, 4) is None
        assert resolve_index(strip, -1, clamp=True) == 27
        assert resolve_index(strip, 99, clamp=True) == 24

        assert led_at_angle(strip, -0.5) == 27
        assert led_at_angle(strip, 0.0) == 27
        assert led_at_angle(strip, 1.0) == 24
        assert led_at_angle(strip, 2.0) == 24
        assert angular_distance(strip, 0.0, 3.0) == pytest.approx(3.0)
        assert trailing_distance(strip, led_pos=3.0, head_pos=1.0, direction=1) == math.inf
        assert trailing_distance(strip, led_pos=0.0, head_pos=2.0, direction=1) == pytest.approx(2.0)


class TestZoneResolutionAndStarterTopologies:
    def test_default_halo2_and_zone_resolution(self) -> None:
        topo = create_default_halo2_topology(total_leds=120)
        assert topo.total_leds == 120
        assert topo.controller_name == "ASUS PRIME B550M-A WIFI II"
        assert topo.zone_index == 1
        assert topo.get_ring("inner_ring").led_indices == tuple(range(0, 8))
        assert topo.get_ring("outer_ring").led_indices == tuple(range(8, 24))

        assert len(resolve_zone_rings(topo, "all")) == 2
        assert resolve_zone_rings(topo, "inner_ring") == (topo.get_ring("inner_ring"),)
        assert len(resolve_zone_rings(topo, "group:halo2_fan_1")) == 2
        assert resolve_zone_leds(topo, "all") == tuple(range(0, 24))
        assert resolve_zone_leds(topo, "all", include_unmapped_for_all=True) == tuple(range(0, 120))

        with pytest.raises(KeyError):
            resolve_zone_rings(topo, "unknown_ring")
        with pytest.raises(KeyError):
            resolve_zone_rings(topo, "group:missing_group")

    def test_multi_halo2_topology(self) -> None:
        topo = create_multi_halo2_topology(fan_count=5)
        assert topo.total_leds == 120
        assert len(topo.rings) == 10
        assert topo.get_ring("fan_5_outer").led_indices == tuple(range(104, 120))
        assert len(resolve_zone_rings(topo, "group:halo2_fan_3")) == 2

    def test_resolve_zone_leds_deduplicates_shared_indices(self) -> None:
        topo = Topology(
            controller_name="ASUS",
            zone_index=1,
            total_leds=8,
            rings=(
                RingZone(id="a", name="A", led_indices=(0, 1, 2, 3)),
                RingZone(id="b", name="B", led_indices=(2, 3, 4, 5)),
            ),
        )
        assert resolve_zone_leds(topo, "all") == (0, 1, 2, 3, 4, 5)


class TestAtomicTopologyPersistence:
    def test_save_load_and_load_or_create(self, tmp_path: Path) -> None:
        target = tmp_path / "config" / "topology.json"
        topo = create_default_halo2_topology(total_leds=48)
        saved_path = save_topology(topo, target)
        assert saved_path == target
        assert target.exists()

        # Verify no leftover temp files remain in target directory.
        assert list(target.parent.iterdir()) == [target]

        loaded = load_topology(target)
        assert loaded == topo

        # load_or_create returns existing file without overwriting.
        second = load_or_create_topology(
            target,
            default_factory=lambda: create_default_halo2_topology(total_leds=24),
        )
        assert second.total_leds == 48

        # load_or_create creates and persists when absent.
        fresh_target = tmp_path / "fresh_topology.json"
        created = load_or_create_topology(fresh_target)
        assert fresh_target.exists()
        assert created.total_leds == 24
        assert load_topology(fresh_target) == created

    def test_load_topology_rejects_corrupt_json(self, tmp_path: Path) -> None:
        bad = tmp_path / "bad.json"
        bad.write_text("{not valid json", encoding="utf-8")
        with pytest.raises(ValueError):
            load_topology(bad)
