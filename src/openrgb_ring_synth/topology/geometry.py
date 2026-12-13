"""Circular ring wrap-around math and topology zone resolution."""

from __future__ import annotations

import math

from openrgb_ring_synth.models import RingZone, Topology


def _check_int(value: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an int, got {type(value).__name__}")
    return value


def _check_finite(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number, got {type(value).__name__}")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return result


def logical_order(ring: RingZone) -> tuple[int, ...]:
    """Return physical LED indices in logical traversal order.

    For circular rings (`is_ring=True`), logical index `0` is anchored at
    `ring.led_indices[start_offset % n]`. Stepping forward (`reverse=False`)
    moves `(offset + k) % n`; stepping reversed (`reverse=True`) moves
    `(offset - k) % n`, preserving the same 12-o'clock anchor LED.

    For linear strips (`is_ring=False`), returns `led_indices` as-is or
    reversed when `reverse=True`.
    """
    n = len(ring.led_indices)
    if ring.is_ring:
        offset = ring.start_offset % n
        step = -1 if ring.reverse else 1
        return tuple(ring.led_indices[(offset + step * k) % n] for k in range(n))
    return tuple(reversed(ring.led_indices)) if ring.reverse else ring.led_indices


def resolve_index(ring: RingZone, logical_pos: int, *, clamp: bool = False) -> int | None:
    """Resolve a logical LED position to its physical LED index.

    - Circular rings (`is_ring=True`) wrap any integer `logical_pos` seamlessly
      modulo `len(ring)`.
    - Linear strips (`is_ring=False`) return `None` when out of bounds unless
      `clamp=True`, in which case positions clamp to `[0, len(ring) - 1]`.
    """
    pos = _check_int(logical_pos, "logical_pos")
    order = logical_order(ring)
    n = len(order)
    if ring.is_ring:
        return order[pos % n]
    if clamp:
        return order[max(0, min(n - 1, pos))]
    if 0 <= pos < n:
        return order[pos]
    return None


def led_at_angle(ring: RingZone, angle_norm: float) -> int:
    """Resolve a normalized position `angle_norm` (`0.0..1.0`) to a physical LED index.

    - Circular rings (`is_ring=True`) wrap any finite float modulo `1.0`.
    - Linear strips (`is_ring=False`) clamp `angle_norm` to `[0.0, 1.0]`.
    """
    angle = _check_finite(angle_norm, "angle_norm")
    order = logical_order(ring)
    n = len(order)
    if ring.is_ring:
        wrapped = angle % 1.0
        idx = int(math.floor(wrapped * n)) % n
        return order[idx]
    clamped = max(0.0, min(1.0, angle))
    if n == 1:
        return order[0]
    idx = min(n - 1, int(math.floor(clamped * n)))
    return order[idx]


def led_angle(ring: RingZone, logical_pos: int) -> float:
    """Return the normalized angle (`0.0..1.0`) for logical position `logical_pos`."""
    pos = _check_int(logical_pos, "logical_pos")
    n = len(ring.led_indices)
    if ring.is_ring:
        return (pos % n) / float(n)
    if not (0 <= pos < n):
        raise IndexError(f"logical_pos {pos} out of range for linear zone of length {n}")
    if n == 1:
        return 0.0
    return pos / float(n - 1)


def ring_positions(ring: RingZone) -> tuple[tuple[int, float], ...]:
    """Return `(physical_led_index, normalized_angle)` pairs in logical order."""
    order = logical_order(ring)
    return tuple((led_idx, led_angle(ring, k)) for k, led_idx in enumerate(order))


def angular_distance(ring: RingZone, pos_a: float, pos_b: float) -> float:
    """Shortest distance in LED units between logical positions `pos_a` and `pos_b`."""
    a = _check_finite(pos_a, "pos_a")
    b = _check_finite(pos_b, "pos_b")
    if ring.is_ring:
        n = float(len(ring.led_indices))
        diff = abs((a - b) % n)
        return min(diff, n - diff)
    return abs(a - b)


def signed_circular_delta(ring: RingZone, target_pos: float, reference_pos: float) -> float:
    """Signed shortest displacement from `reference_pos` to `target_pos` in LED units.

    On a circular ring of length `n`, returns a value in `(-n/2, +n/2]`.
    """
    target = _check_finite(target_pos, "target_pos")
    ref = _check_finite(reference_pos, "reference_pos")
    if ring.is_ring:
        n = float(len(ring.led_indices))
        delta = (target - ref) % n
        if delta > n / 2.0:
            delta -= n
        return delta
    return target - ref


def trailing_distance(
    ring: RingZone,
    led_pos: float,
    head_pos: float,
    *,
    direction: int = 1,
) -> float:
    """Distance strictly behind a moving head traveling in `direction` (`+1` or `-1`).

    On circular rings (`is_ring=True`), wraps seamlessly across the `0 <-> n-1`
    seam and returns a value in `[0.0, n)`.
    On linear strips (`is_ring=False`), returns non-negative distance behind
    the head or `math.inf` if the LED is ahead of the head.
    """
    led = _check_finite(led_pos, "led_pos")
    head = _check_finite(head_pos, "head_pos")
    dir_sign = _check_int(direction, "direction")
    if dir_sign == 0:
        raise ValueError("direction must be non-zero (+1 or -1)")

    if ring.is_ring:
        n = float(len(ring.led_indices))
        raw = (head - led) if dir_sign > 0 else (led - head)
        return raw % n

    raw = (head - led) if dir_sign > 0 else (led - head)
    return raw if raw >= 0.0 else math.inf


def resolve_zone_rings(topology: Topology, zone_id: str) -> tuple[RingZone, ...]:
    """Resolve a layer's `zone_id` into its target `RingZone` tuple.

    Supported selectors:
    - `"all"`: every mapped `RingZone` in `topology.rings`.
    - `"group:<group_name>"`: every `RingZone` belonging to `<group_name>`.
    - `<ring_id>`: the single `RingZone` matching `ring.id`.
    """
    if not isinstance(zone_id, str) or not zone_id.strip():
        raise ValueError("zone_id must be a non-empty string")
    if zone_id == "all":
        return topology.rings
    if zone_id.startswith("group:"):
        group_name = zone_id[len("group:") :]
        if not group_name:
            raise ValueError("Group zone selector 'group:' must specify a group name")
        matches = tuple(ring for ring in topology.rings if ring.group == group_name)
        if not matches:
            raise KeyError(f"No RingZone found for group {group_name!r}")
        return matches
    return (topology.get_ring(zone_id),)


def resolve_zone_leds(
    topology: Topology,
    zone_id: str,
    *,
    include_unmapped_for_all: bool = False,
) -> tuple[int, ...]:
    """Resolve a `zone_id` into deduplicated physical LED indices in deterministic order."""
    if zone_id == "all" and include_unmapped_for_all:
        return tuple(range(topology.total_leds))
    rings = resolve_zone_rings(topology, zone_id)
    seen: set[int] = set()
    ordered: list[int] = []
    for ring in rings:
        for led_idx in logical_order(ring):
            if led_idx not in seen:
                seen.add(led_idx)
                ordered.append(led_idx)
    return tuple(ordered)
