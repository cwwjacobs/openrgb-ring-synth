"""Starter topologies and atomic JSON topology persistence."""

from __future__ import annotations

from collections.abc import Callable
import json
import os
from pathlib import Path
import tempfile

from openrgb_ring_synth.models import RingZone, Topology

DEFAULT_CONTROLLER_NAME = "ASUS PRIME B550M-A WIFI II"
DEFAULT_ZONE_INDEX = 1
HALO2_INNER_LED_COUNT = 8
HALO2_OUTER_LED_COUNT = 16
HALO2_LEDS_PER_FAN = HALO2_INNER_LED_COUNT + HALO2_OUTER_LED_COUNT
MAX_HEADER_LEDS = 500


def create_default_halo2_topology(
    *,
    total_leds: int = HALO2_LEDS_PER_FAN,
    controller_name: str = DEFAULT_CONTROLLER_NAME,
    zone_index: int = DEFAULT_ZONE_INDEX,
    name: str = "Cooler Master MF120 Halo2 Starter",
    description: str = (
        "Starter 24-LED dual-loop topology (inner_ring 0..7, outer_ring 8..23) "
        "for ASUS PRIME B550M-A WIFI II Addressable RGB Header 1. "
        "Verify and customize exact fan indices with the interactive LED Mapper."
    ),
) -> Topology:
    """Build a Cooler Master MF120 Halo2-friendly dual-loop starter topology.

    `total_leds` defaults to 24 and may be configured up to 500 (e.g., 120 to
    match an untrimmed OpenRGB header zone) while keeping `inner_ring` [0..7]
    and `outer_ring` [8..23] mapped cleanly.
    """
    if isinstance(total_leds, bool) or not isinstance(total_leds, int):
        raise TypeError(f"total_leds must be an int, got {type(total_leds).__name__}")
    if total_leds < HALO2_LEDS_PER_FAN or total_leds > MAX_HEADER_LEDS:
        raise ValueError(
            f"total_leds must be between {HALO2_LEDS_PER_FAN} and {MAX_HEADER_LEDS}, got {total_leds}"
        )

    inner_ring = RingZone(
        id="inner_ring",
        name="Halo2 Inner Ring",
        led_indices=tuple(range(0, HALO2_INNER_LED_COUNT)),
        is_ring=True,
        reverse=False,
        start_offset=0,
        group="halo2_fan_1",
    )
    outer_ring = RingZone(
        id="outer_ring",
        name="Halo2 Outer Ring",
        led_indices=tuple(range(HALO2_INNER_LED_COUNT, HALO2_LEDS_PER_FAN)),
        is_ring=True,
        reverse=False,
        start_offset=0,
        group="halo2_fan_1",
    )
    return Topology(
        controller_name=controller_name,
        zone_index=zone_index,
        total_leds=total_leds,
        rings=(inner_ring, outer_ring),
        name=name,
        description=description,
    )


def create_multi_halo2_topology(
    fan_count: int = 1,
    *,
    total_leds: int | None = None,
    controller_name: str = DEFAULT_CONTROLLER_NAME,
    zone_index: int = DEFAULT_ZONE_INDEX,
    name: str | None = None,
) -> Topology:
    """Build a sequential multi-fan Halo2 topology (`fan_count * 24` LEDs)."""
    if isinstance(fan_count, bool) or not isinstance(fan_count, int):
        raise TypeError(f"fan_count must be an int, got {type(fan_count).__name__}")
    if fan_count < 1:
        raise ValueError(f"fan_count must be >= 1, got {fan_count}")

    required_leds = fan_count * HALO2_LEDS_PER_FAN
    resolved_total = required_leds if total_leds is None else total_leds
    if isinstance(resolved_total, bool) or not isinstance(resolved_total, int):
        raise TypeError(f"total_leds must be an int, got {type(resolved_total).__name__}")
    if resolved_total < required_leds or resolved_total > MAX_HEADER_LEDS:
        raise ValueError(
            f"total_leds must be between {required_leds} and {MAX_HEADER_LEDS}, got {resolved_total}"
        )

    if fan_count == 1:
        return create_default_halo2_topology(
            total_leds=resolved_total,
            controller_name=controller_name,
            zone_index=zone_index,
            name=name or "Cooler Master MF120 Halo2 Starter",
        )

    rings: list[RingZone] = []
    for fan_idx in range(fan_count):
        base = fan_idx * HALO2_LEDS_PER_FAN
        fan_num = fan_idx + 1
        group_name = f"halo2_fan_{fan_num}"
        rings.append(
            RingZone(
                id=f"fan_{fan_num}_inner",
                name=f"Fan {fan_num} Inner Ring",
                led_indices=tuple(range(base, base + HALO2_INNER_LED_COUNT)),
                is_ring=True,
                reverse=False,
                start_offset=0,
                group=group_name,
            )
        )
        rings.append(
            RingZone(
                id=f"fan_{fan_num}_outer",
                name=f"Fan {fan_num} Outer Ring",
                led_indices=tuple(range(base + HALO2_INNER_LED_COUNT, base + HALO2_LEDS_PER_FAN)),
                is_ring=True,
                reverse=False,
                start_offset=0,
                group=group_name,
            )
        )

    return Topology(
        controller_name=controller_name,
        zone_index=zone_index,
        total_leds=resolved_total,
        rings=tuple(rings),
        name=name or f"Cooler Master MF120 Halo2 ({fan_count}x Fans)",
        description=f"Sequential {fan_count}-fan MF120 Halo2 topology ({resolved_total} LEDs total).",
    )


def save_topology(topology: Topology, path: str | Path) -> Path:
    """Atomically write `topology` as formatted JSON to `path`."""
    if not isinstance(topology, Topology):
        raise TypeError(f"topology must be Topology, got {type(topology).__name__}")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(topology.to_dict(), indent=2, sort_keys=False) + "\n"

    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=str(target.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return target


def load_topology(path: str | Path) -> Topology:
    """Load and validate a `Topology` from a JSON file."""
    source = Path(path)
    raw_text = source.read_text(encoding="utf-8")
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid topology JSON in {source}: {exc}") from exc
    return Topology.from_dict(parsed)


def load_or_create_topology(
    path: str | Path,
    *,
    default_factory: Callable[[], Topology] = create_default_halo2_topology,
) -> Topology:
    """Load a `Topology` from `path`, or create and persist a starter topology if absent."""
    target = Path(path)
    if target.exists():
        return load_topology(target)
    topology = default_factory()
    save_topology(topology, target)
    return topology
