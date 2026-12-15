"""Integrated real-time engine loop, interactive LED ring mapper, and thread-safe state hub.

Composes KSL-01 (`models`, `topology`, `sdk`), KSL-02 (`audio`), and KSL-03 (`compositor`)
into a single resilient runtime supporting:
- LIVE audio-reactive rendering at `preset.fps` with onset latching and zero-bleed output.
- Graceful offline/preview execution with automatic OpenRGB SDK reconnect backoff.
- Interactive MAPPER mode for single-LED, range, explicit-index, and ring probing + atomic
  topology persistence.
- Thread-safe live mutations and telemetry snapshots for the localhost Web UI & CLI.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import Enum
import json
import math
import os
from pathlib import Path
import tempfile
import threading
import time
from typing import Any

from openrgb_ring_synth.audio.capture import (
    CaptureConfig,
    CaptureState,
    PcmStream,
    PipeWireMonitorCapture,
    list_monitor_sources,
    validate_monitor_device,
)
from openrgb_ring_synth.compositor.base import require_bool, require_float, require_int
from openrgb_ring_synth.compositor.engine import CompositedFrame, ZeroBleedCompositor
from openrgb_ring_synth.compositor.presets import (
    PresetStore,
    check_preset_topology,
    validate_preset_id,
)
from openrgb_ring_synth.compositor.registry import LayerRegistry, create_default_registry
from openrgb_ring_synth.models import (
    BLACK,
    SCHEMA_VERSION,
    WHITE,
    AudioFrame,
    BandConfig,
    BandSignal,
    BlendMode,
    LayerSpec,
    Preset,
    RgbColor,
    Topology,
    default_band_configs,
)
from openrgb_ring_synth.sdk.client import ConnectionState, OpenRGBClient, OpenRGBConnectionError
from openrgb_ring_synth.sdk.protocol import DEFAULT_HOST, DEFAULT_PORT, OpenRGBError
from openrgb_ring_synth.topology.geometry import logical_order
from openrgb_ring_synth.topology.store import (
    create_default_halo2_topology,
    create_multi_halo2_topology,
    load_topology,
    save_topology,
)

DEFAULT_TOPOLOGY_PATH = Path("runtime/topology.json")
DEFAULT_PRESETS_DIR = Path("presets")
DEFAULT_SESSION_PATH = Path("runtime/session.json")
_DEFAULT_ONSET_HOLD_S = 0.12
_MAX_STEP_DT_S = 0.25

# "Find my fans" probe: consecutive LED blocks painted in clearly distinct colors so the
# operator can identify physical fan/chain order at a glance (red, green, blue, yellow,
# magenta, cyan, orange, white).
FAN_FINDER_COLORS: tuple[RgbColor, ...] = (
    RgbColor(255, 0, 0),
    RgbColor(0, 255, 0),
    RgbColor(0, 0, 255),
    RgbColor(255, 255, 0),
    RgbColor(255, 0, 255),
    RgbColor(0, 255, 255),
    RgbColor(255, 128, 0),
    RgbColor(255, 255, 255),
)
DEFAULT_FAN_FINDER_BLOCK = 24
_MAX_FAN_FINDER_COLORS = 32


class EngineConflictError(ValueError):
    """Raised when a mutation conflicts with an existing resource ID (maps to HTTP 409)."""


class EngineMode(str, Enum):
    """Operational runtime mode for `RingSynthEngine`."""

    LIVE = "live"
    MAPPER = "mapper"


@dataclass(frozen=True)
class MapperState:
    """Immutable snapshot of the interactive LED ring mapper probe state."""

    active: bool = False
    probe_kind: str = "none"
    highlighted_indices: tuple[int, ...] = ()
    probe_color: RgbColor = WHITE
    background_color: RgbColor = BLACK
    ring_id: str | None = None
    start_index: int | None = None
    end_index: int | None = None
    sdk_pushed: bool = False
    block_size: int | None = None
    block_colors: tuple[RgbColor, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "active": self.active,
            "probe_kind": self.probe_kind,
            "highlighted_indices": list(self.highlighted_indices),
            "probe_color": self.probe_color.to_hex(),
            "background_color": self.background_color.to_hex(),
            "ring_id": self.ring_id,
            "start_index": self.start_index,
            "end_index": self.end_index,
            "sdk_pushed": self.sdk_pushed,
            "block_size": self.block_size,
            "block_colors": [c.to_hex() for c in self.block_colors],
        }


def _create_fallback_preset() -> Preset:
    """Build a safe zero-bleed starter preset when a presets directory is empty."""
    return Preset(
        id="default-ice-flash",
        name="Default Ice Comet + Bass Flash",
        description="Built-in fallback preset when no preset JSON files exist on disk.",
        gamma=2.2,
        master_brightness=1.0,
        fps=60,
        bands=default_band_configs(),
        layers=(
            LayerSpec(
                id="ice_comet",
                type="audio_comet",
                name="Blue-Ice Orbit Comet",
                enabled=True,
                zone_id="all",
                band_id="kick",
                color=RgbColor.from_hex("#38A6FF"),
                brightness_cap=1.0,
                blend_mode=BlendMode.REPLACE,
            ),
            LayerSpec(
                id="bass_flash",
                type="band_flash",
                name="Sub-Bass Neon Flash",
                enabled=True,
                zone_id="all",
                band_id="sub_bass",
                color=RgbColor.from_hex("#39FF14"),
                brightness_cap=0.55,
                blend_mode=BlendMode.REPLACE,
            ),
        ),
    )


def _build_probe_buffer(
    total_leds: int,
    indices: Sequence[int],
    color: RgbColor,
    background: RgbColor,
) -> tuple[RgbColor, ...]:
    buf = [background] * total_leds
    for idx in indices:
        if 0 <= idx < total_leds:
            buf[idx] = color
    return tuple(buf)


def _build_block_buffer(
    total_leds: int,
    block_size: int,
    colors: Sequence[RgbColor],
) -> tuple[RgbColor, ...]:
    """Paint consecutive `block_size` LED blocks with `colors`, cycling when blocks outnumber colors."""
    return tuple(colors[(idx // block_size) % len(colors)] for idx in range(total_leds))


class RingSynthEngine:
    """Integrated real-time lighting engine bridging PipeWire audio, compositor, mapper, and SDK."""

    def __init__(
        self,
        *,
        topology: Topology | None = None,
        topology_path: str | Path = DEFAULT_TOPOLOGY_PATH,
        presets_dir: str | Path = DEFAULT_PRESETS_DIR,
        session_path: str | Path | None = None,
        initial_preset: str | Preset | None = None,
        registry: LayerRegistry | None = None,
        audio_capture: PipeWireMonitorCapture | Any | None = None,
        enable_audio: bool = True,
        audio_config: CaptureConfig | None = None,
        audio_stream_factory: Callable[[tuple[str, ...]], PcmStream] | None = None,
        manage_audio_lifecycle: bool | None = None,
        sdk_client: OpenRGBClient | Any | None = None,
        enable_sdk: bool = True,
        openrgb_host: str = DEFAULT_HOST,
        openrgb_port: int = DEFAULT_PORT,
        clock: Callable[[], float] = time.monotonic,
        onset_hold_s: float = _DEFAULT_ONSET_HOLD_S,
        sdk_max_fps: float | None = None,
    ) -> None:
        require_bool(enable_audio, "enable_audio")
        require_bool(enable_sdk, "enable_sdk")
        if manage_audio_lifecycle is not None:
            require_bool(manage_audio_lifecycle, "manage_audio_lifecycle")
        self._onset_hold_s = require_float(onset_hold_s, "onset_hold_s", min_value=0.0, max_value=2.0)
        # OpenRGB never acknowledges LED frames; pushing faster than the hardware applies them
        # builds an unbounded server-side backlog (growing LED lag, stalled SDK queries).
        # `sdk_max_fps` caps LIVE pushes (latest frame wins); None = push every rendered frame.
        self._sdk_min_interval: float | None = (
            None
            if sdk_max_fps is None
            else 1.0 / require_float(sdk_max_fps, "sdk_max_fps", min_value=1.0, max_value=240.0)
        )
        self._last_sdk_push_ts: float | None = None

        self._clock: Callable[[], float] = clock
        self._registry: LayerRegistry = (
            registry if registry is not None else create_default_registry()
        )
        self._preset_store: PresetStore = PresetStore(presets_dir, registry=self._registry)
        self._topology_path: Path = Path(topology_path)
        self._session_path: Path | None = None if session_path is None else Path(session_path)
        session_data = self._read_session_file()

        if topology is not None:
            if not isinstance(topology, Topology):
                raise TypeError(f"topology must be Topology, got {type(topology).__name__}")
            resolved_topology = topology
        elif self._topology_path.is_file():
            resolved_topology = load_topology(self._topology_path)
        else:
            resolved_topology = create_default_halo2_topology()
        self._topology: Topology = resolved_topology

        saved_preset_id = session_data.get("active_preset_id")
        active_preset, is_dirty = self._load_initial_preset(
            initial_preset,
            session_preset_id=saved_preset_id if isinstance(saved_preset_id, str) else None,
        )
        self._compositor: ZeroBleedCompositor = ZeroBleedCompositor(
            active_preset,
            registry=self._registry,
        )
        self._dirty: bool = is_dirty

        # Concurrency: `_lock` guards engine/compositor/mapper state; `_sdk_lock` serializes
        # network I/O so REST/WS telemetry reads never block on OpenRGB TCP timeouts.
        self._lock = threading.RLock()
        self._sdk_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._sdk_frame_event = threading.Event()
        self._pending_sdk_frame: tuple[str, int, tuple[RgbColor, ...], int] | None = None
        self._loop_thread: threading.Thread | None = None
        self._sdk_thread: threading.Thread | None = None

        # Audio subsystem setup (read-only PipeWire sink monitor via CaptureConfig validation).
        self._audio_enabled: bool = enable_audio
        self._audio_capture: PipeWireMonitorCapture | Any | None = None
        self._manage_audio_lifecycle: bool = False
        resolved_audio_config = audio_config
        if resolved_audio_config is None:
            saved_audio_dev = session_data.get("audio_device")
            if isinstance(saved_audio_dev, str):
                try:
                    resolved_audio_config = CaptureConfig(
                        device=validate_monitor_device(saved_audio_dev)
                    )
                except (TypeError, ValueError):
                    resolved_audio_config = None
        if audio_capture is not None:
            self._audio_capture = audio_capture
            self._manage_audio_lifecycle = (
                False if manage_audio_lifecycle is None else manage_audio_lifecycle
            )
            if active_preset.bands and hasattr(audio_capture, "update_bands"):
                audio_capture.update_bands(active_preset.bands)
        elif enable_audio:
            self._audio_capture = PipeWireMonitorCapture(
                config=resolved_audio_config,
                bands=active_preset.bands if active_preset.bands else default_band_configs(),
                stream_factory=audio_stream_factory,
                clock=clock,
                on_frame=self.on_audio_frame,
            )
            self._manage_audio_lifecycle = (
                True if manage_audio_lifecycle is None else manage_audio_lifecycle
            )

        # OpenRGB SDK subsystem setup (strictly localhost TCP Direct mode).
        self._sdk_enabled: bool = enable_sdk
        self._sdk_client: OpenRGBClient | Any | None = None
        self._owns_sdk: bool = False
        if sdk_client is not None:
            self._sdk_client = sdk_client
            self._owns_sdk = False
        elif enable_sdk:
            self._sdk_client = OpenRGBClient(
                host=openrgb_host,
                port=openrgb_port,
                clock=clock,
            )
            self._owns_sdk = True

        # Cached SDK controller target metadata (guarded by `_sdk_lock`, snapshotted under `_lock`).
        self._sdk_device_idx: int | None = None
        self._sdk_resolved_controller: str | None = None
        self._sdk_target_controller_query: str | None = None
        self._sdk_seen_device_list_updates: int = -1
        self._sdk_last_error: str | None = None
        self._discovery_due = 0.0
        self._sdk_controllers_summary: list[dict[str, Any]] = []

        # Runtime frame / mode / mapper / onset latching state.
        self._mode: EngineMode = EngineMode.LIVE
        self._sdk_epoch: int = 0
        self._mapper_state: MapperState = MapperState()
        self._mapper_preview: tuple[RgbColor, ...] = (BLACK,) * self._topology.total_leds

        now = float(self._clock())
        self._latest_audio_frame: AudioFrame = AudioFrame.silent(
            timestamp=now,
            band_ids=tuple(b.id for b in active_preset.bands),
            source_connected=False,
            sequence=0,
        )
        self._latest_frame: CompositedFrame = CompositedFrame(
            preview_colors=(BLACK,) * self._topology.total_leds,
            led_colors=(BLACK,) * self._topology.total_leds,
            winning_layers=(None,) * self._topology.total_leds,
            preset_id=active_preset.id,
            timestamp=now,
            blackout=False,
        )
        self._last_consumed_audio_seq: int = -1
        self._latched_onsets: dict[str, tuple[float, float]] = {}
        self._last_onset_at: dict[str, float] = {}
        self._frame_timestamps: deque[float] = deque(maxlen=30)
        self._fps_measured: float = 0.0
        self._last_step_ts: float | None = None
        self._frames_rendered: int = 0
        self._sdk_frames_pushed: int = 0

    def _read_session_file(self) -> dict[str, Any]:
        if self._session_path is None or not self._session_path.is_file():
            return {}
        try:
            raw = json.loads(self._session_path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except Exception:
            return {}

    def _persist_session(self) -> None:
        path = self._session_path
        if path is None:
            return
        with self._lock:
            preset_id = self._compositor.preset.id
            audio_device: str | None = None
            if self._audio_capture is not None and hasattr(self._audio_capture, "config"):
                audio_device = getattr(self._audio_capture.config, "device", None)
        payload = json.dumps(
            {
                "active_preset_id": preset_id,
                "audio_device": audio_device,
            },
            indent=2,
        ) + "\n"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(
                prefix=f".{path.name}.",
                suffix=".tmp",
                dir=str(path.parent),
            )
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp_path, path)
            except Exception:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
                raise
        except OSError:
            pass

    def _load_initial_preset(
        self,
        initial_preset: str | Preset | None,
        *,
        session_preset_id: str | None = None,
    ) -> tuple[Preset, bool]:
        if isinstance(initial_preset, Preset):
            for spec in initial_preset.layers:
                self._registry.validate_spec(spec)
            is_saved = self._preset_store.exists(initial_preset.id)
            return initial_preset, (not is_saved)
        if isinstance(initial_preset, str):
            return self._preset_store.load(initial_preset), False
        if initial_preset is not None:
            raise TypeError(
                f"initial_preset must be Preset, preset ID str, or None, got {type(initial_preset).__name__}"
            )
        if session_preset_id:
            try:
                safe_saved = validate_preset_id(session_preset_id)
                if self._preset_store.exists(safe_saved):
                    return self._preset_store.load(safe_saved), False
            except Exception:
                pass
        if self._preset_store.exists("ice-comet-bass-flash"):
            return self._preset_store.load("ice-comet-bass-flash"), False
        available = self._preset_store.list_ids()
        if available:
            return self._preset_store.load(available[0]), False
        return _create_fallback_preset(), True

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def registry(self) -> LayerRegistry:
        return self._registry

    @property
    def preset_store(self) -> PresetStore:
        return self._preset_store

    @property
    def topology_path(self) -> Path:
        return self._topology_path

    @property
    def topology(self) -> Topology:
        with self._lock:
            return self._topology

    @property
    def preset(self) -> Preset:
        with self._lock:
            return self._compositor.preset

    @property
    def mode(self) -> EngineMode:
        with self._lock:
            return self._mode

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._loop_thread is not None and self._loop_thread.is_alive()

    @property
    def audio_capture(self) -> PipeWireMonitorCapture | Any | None:
        return self._audio_capture

    @property
    def sdk_client(self) -> OpenRGBClient | Any | None:
        return self._sdk_client

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Start audio capture (if managed) and the real-time render loop thread (idempotent)."""
        with self._lock:
            if self._loop_thread is not None and self._loop_thread.is_alive():
                return
            self._stop_event.clear()
            self._wake_event.clear()
            self._sdk_frame_event.clear()
            self._pending_sdk_frame = None
            self._last_step_ts = float(self._clock())
            self._frame_timestamps.clear()
            self._fps_measured = 0.0

            if self._audio_capture is not None and self._manage_audio_lifecycle:
                self._audio_capture.start()

            if self._sdk_client is not None:
                sdk_thread = threading.Thread(
                    target=self._sdk_push_loop,
                    name="openrgb-ring-synth-sdk-pusher",
                    daemon=True,
                )
                self._sdk_thread = sdk_thread
                sdk_thread.start()

            thread = threading.Thread(
                target=self._run_loop,
                name="openrgb-ring-synth-engine",
                daemon=True,
            )
            self._loop_thread = thread
            thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        """Stop the render loop, SDK pusher, managed audio capture, and owned SDK socket cleanly."""
        self._stop_event.set()
        self._wake_event.set()
        self._sdk_frame_event.set()
        with self._lock:
            thread = self._loop_thread
            sdk_thread = self._sdk_thread
            self._pending_sdk_frame = None

        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)
        if sdk_thread is not None and sdk_thread is not threading.current_thread():
            sdk_thread.join(timeout=timeout)

        with self._lock:
            if thread is None or not thread.is_alive():
                self._loop_thread = None
            if sdk_thread is None or not sdk_thread.is_alive():
                self._sdk_thread = None
            self._fps_measured = 0.0

        if self._audio_capture is not None and self._manage_audio_lifecycle:
            try:
                self._audio_capture.stop(timeout=timeout)
            except TypeError:
                self._audio_capture.stop()

        if self._sdk_client is not None and self._owns_sdk:
            with self._sdk_lock:
                try:
                    self._sdk_client.disconnect()
                except Exception:
                    pass
                self._invalidate_sdk_target_locked()

    def __enter__(self) -> RingSynthEngine:
        self.start()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.stop()

    # ------------------------------------------------------------------
    # Audio Coupling & Real-Time Loop
    # ------------------------------------------------------------------

    def on_audio_frame(self, frame: AudioFrame) -> None:
        """Callback latching transient band onsets arriving between render frames."""
        if not isinstance(frame, AudioFrame):
            return
        now = float(self._clock())
        with self._lock:
            for band_id, sig in frame.bands.items():
                if sig.onset:
                    prev = self._latched_onsets.get(band_id)
                    if prev is None:
                        self._latched_onsets[band_id] = (sig.onset_strength, sig.level)
                    else:
                        self._latched_onsets[band_id] = (
                            max(prev[0], sig.onset_strength),
                            max(prev[1], sig.level),
                        )
                    self._last_onset_at[band_id] = now

    def _consume_audio_frame_locked(
        self,
        override: AudioFrame | None,
        now: float,
    ) -> AudioFrame:
        if override is not None:
            if not isinstance(override, AudioFrame):
                raise TypeError(f"audio_frame must be AudioFrame, got {type(override).__name__}")
            for band_id, sig in override.bands.items():
                if sig.onset:
                    self._last_onset_at[band_id] = now
            self._latched_onsets.clear()
            self._last_consumed_audio_seq = override.sequence
            self._latest_audio_frame = override
            return override

        if self._audio_capture is None:
            frame = AudioFrame.silent(
                timestamp=now,
                band_ids=tuple(b.id for b in self._compositor.preset.bands),
                source_connected=False,
                sequence=0,
            )
            self._latest_audio_frame = frame
            return frame

        raw = self._audio_capture.latest_frame()
        same_seq = raw.sequence == self._last_consumed_audio_seq
        latched = dict(self._latched_onsets)
        self._latched_onsets.clear()
        self._last_consumed_audio_seq = raw.sequence

        merged_bands: dict[str, BandSignal] = {}
        changed = False
        for band_id, sig in raw.bands.items():
            latched_hit = latched.pop(band_id, None)
            if latched_hit is not None:
                strength, level = latched_hit
                merged_bands[band_id] = BandSignal(
                    band_id=band_id,
                    level=max(sig.level, level),
                    raw_energy=sig.raw_energy,
                    baseline=sig.baseline,
                    flux=sig.flux,
                    onset=True,
                    onset_strength=max(sig.onset_strength, strength),
                )
                self._last_onset_at[band_id] = now
                changed = True
            elif same_seq and sig.onset:
                # Suppress duplicate onset trigger when rendering faster than audio hop rate.
                merged_bands[band_id] = BandSignal(
                    band_id=band_id,
                    level=sig.level,
                    raw_energy=sig.raw_energy,
                    baseline=sig.baseline,
                    flux=sig.flux,
                    onset=False,
                    onset_strength=0.0,
                )
                changed = True
            else:
                if sig.onset:
                    self._last_onset_at[band_id] = now
                merged_bands[band_id] = sig

        for band_id, (strength, level) in latched.items():
            merged_bands[band_id] = BandSignal(
                band_id=band_id,
                level=level,
                onset=True,
                onset_strength=strength,
            )
            self._last_onset_at[band_id] = now
            changed = True

        final_frame = replace(raw, bands=merged_bands) if changed else raw
        self._latest_audio_frame = final_frame
        return final_frame

    def step(
        self,
        dt: float | None = None,
        *,
        audio_frame: AudioFrame | None = None,
        push_sdk: bool = True,
    ) -> CompositedFrame:
        """Advance the engine by a single deterministic frame and push to SDK if in LIVE mode."""
        require_bool(push_sdk, "push_sdk")
        now = float(self._clock())

        with self._lock:
            if dt is None:
                if self._last_step_ts is None:
                    delta = 1.0 / float(self._compositor.preset.fps)
                else:
                    raw_dt = now - self._last_step_ts
                    delta = max(0.0, min(_MAX_STEP_DT_S, raw_dt))
            else:
                delta = require_float(dt, "dt", min_value=0.0)
            self._last_step_ts = now

            if self._mode is EngineMode.MAPPER:
                preview = self._mapper_preview
                frame = CompositedFrame(
                    preview_colors=preview,
                    led_colors=preview,
                    winning_layers=(None,) * len(preview),
                    preset_id=self._compositor.preset.id,
                    timestamp=now,
                    blackout=self._compositor.blackout_enabled,
                )
                self._latest_frame = frame
                return frame

            consumed_audio = self._consume_audio_frame_locked(audio_frame, now)
            topology = self._topology
            frame = self._compositor.render(delta, consumed_audio, topology)
            self._latest_frame = frame
            self._frames_rendered += 1
            self._record_fps_tick_locked(now)
            target_controller = topology.controller_name
            target_zone = topology.zone_index
            led_colors = frame.led_colors
            epoch = self._sdk_epoch
            async_sdk = (
                push_sdk
                and self._sdk_thread is not None
                and self._sdk_thread.is_alive()
            )
            if async_sdk:
                self._pending_sdk_frame = (target_controller, target_zone, led_colors, epoch)
                self._sdk_frame_event.set()
                push_due = False
            else:
                push_due = push_sdk and self._sdk_push_due_locked(now)

        if push_due:
            self._push_frame_to_sdk(
                target_controller,
                target_zone,
                led_colors,
                expected_epoch=epoch,
                fence=False,
            )
        return frame

    def _sdk_push_loop(self) -> None:
        """Latest-frame-wins hardware-fenced SDK pusher preventing OpenRGB server queue lag."""
        while not self._stop_event.is_set():
            self._sdk_frame_event.wait(timeout=0.05)
            if self._stop_event.is_set():
                break
            self._sdk_frame_event.clear()

            with self._lock:
                pending = self._pending_sdk_frame
                self._pending_sdk_frame = None
                interval = self._sdk_min_interval
                last_push = self._last_sdk_push_ts

            if pending is None:
                continue

            if interval is not None and last_push is not None:
                now = float(self._clock())
                remaining = interval - (now - last_push)
                if remaining > 0.002:
                    self._stop_event.wait(timeout=remaining)
                    if self._stop_event.is_set():
                        break
                    with self._lock:
                        fresher = self._pending_sdk_frame
                        if fresher is not None:
                            pending = fresher
                            self._pending_sdk_frame = None

            ctrl_name, zone_idx, colors, epoch = pending
            with self._lock:
                self._last_sdk_push_ts = float(self._clock())
            self._push_frame_to_sdk(
                ctrl_name,
                zone_idx,
                colors,
                expected_epoch=epoch,
                fence=True,
            )

    def _sdk_push_due_locked(self, now: float) -> bool:
        """Return True (and record the push time) when a LIVE frame may go to the SDK now."""
        interval = self._sdk_min_interval
        last = self._last_sdk_push_ts
        # 5% tolerance absorbs render-loop jitter so a 60 fps loop capped at 30 pushes every 2nd frame.
        if interval is not None and last is not None and (now - last) < interval * 0.95:
            return False
        self._last_sdk_push_ts = now
        return True

    def _record_fps_tick_locked(self, now: float) -> None:
        self._frame_timestamps.append(now)
        if len(self._frame_timestamps) >= 2:
            span = self._frame_timestamps[-1] - self._frame_timestamps[0]
            if span > 0.0:
                self._fps_measured = (len(self._frame_timestamps) - 1) / span

    def _run_loop(self) -> None:
        next_deadline = float(self._clock())
        while not self._stop_event.is_set():
            with self._lock:
                mode = self._mode
                fps = self._compositor.preset.fps

            if mode is EngineMode.MAPPER:
                with self._lock:
                    self._fps_measured = 0.0
                    self._frame_timestamps.clear()
                self._wake_event.wait(timeout=0.05)
                self._wake_event.clear()
                next_deadline = float(self._clock())
                continue

            self.step()
            frame_period = 1.0 / float(max(1, fps))
            now = float(self._clock())
            next_deadline += frame_period
            if next_deadline < now - frame_period:
                next_deadline = now + frame_period
            sleep_for = next_deadline - now
            if sleep_for > 0.0:
                if self._wake_event.wait(timeout=sleep_for):
                    self._wake_event.clear()
                    next_deadline = float(self._clock())

    # ------------------------------------------------------------------
    # OpenRGB SDK Resolution & Push Helpers
    # ------------------------------------------------------------------

    def _invalidate_sdk_target_locked(self) -> None:
        self._sdk_device_idx = None
        self._sdk_resolved_controller = None
        self._sdk_target_controller_query = None
        self._sdk_seen_device_list_updates = -1
        self._discovery_due = 0.0

    def _resolve_sdk_device_locked(self, controller_name: str, zone_index: int) -> int | None:
        client = self._sdk_client
        if client is None:
            return None
        if not client.ensure_connected():
            self._invalidate_sdk_target_locked()
            self._sdk_last_error = getattr(client, "last_error", None)
            return None

        updates_counter = getattr(client, "device_list_updates", 0)
        if (
            self._sdk_device_idx is not None
            and self._sdk_target_controller_query == controller_name
            and self._sdk_seen_device_list_updates == updates_counter
        ):
            return self._sdk_device_idx

        # Bound polling while the user chooses a header or the target is missing.
        if self._clock() < self._discovery_due and self._sdk_seen_device_list_updates == updates_counter:
            return None
        self._discovery_due = self._clock() + 2.0
        self._sdk_seen_device_list_updates = updates_counter
        try:
            controllers = client.get_controllers()
            self._sdk_controllers_summary = [
                {
                    "index": ctrl.index,
                    "name": ctrl.name,
                    "zones": [
                        {"index": z.index, "name": z.name, "leds_count": z.leds_count}
                        for z in ctrl.zones
                    ],
                }
                for ctrl in controllers
            ]
            if controller_name == "Unconfigured":
                self._sdk_last_error = "Choose a header in Setup to enable lighting."
                return None
            ctrl = client.find_controller(controller_name, refresh=False)
            if ctrl is None:
                self._sdk_device_idx = None
                self._sdk_resolved_controller = None
                self._sdk_target_controller_query = controller_name
                self._sdk_seen_device_list_updates = updates_counter
                self._sdk_last_error = (
                    f"Controller {controller_name!r} not found on OpenRGB SDK server"
                )
                return None
            if zone_index < 0 or zone_index >= len(ctrl.zones):
                self._sdk_device_idx = None
                self._sdk_resolved_controller = ctrl.name
                self._sdk_target_controller_query = controller_name
                self._sdk_seen_device_list_updates = updates_counter
                self._sdk_last_error = (
                    f"Zone index {zone_index} out of range for controller {ctrl.name!r} "
                    f"(zones={len(ctrl.zones)})"
                )
                return None
            zone = ctrl.zones[zone_index]
            with self._lock:
                desired_leds = self._topology.total_leds
            if (
                zone.leds_count != desired_leds
                and zone.leds_min <= desired_leds <= zone.leds_max
                and hasattr(client, "resize_zone")
            ):
                if client.resize_zone(ctrl.index, zone_index, desired_leds):
                    # Refresh controller list so cached zone sizes and updates_counter stay synced.
                    controllers = client.get_controllers()
                    updates_counter = getattr(client, "device_list_updates", updates_counter)
                    self._sdk_controllers_summary = [
                        {
                            "index": c.index,
                            "name": c.name,
                            "zones": [
                                {"index": z.index, "name": z.name, "leds_count": z.leds_count}
                                for z in c.zones
                            ],
                        }
                        for c in controllers
                    ]
            # Re-read the actual size after a resize. Never send partial or oversize frames.
            current = next((c for c in controllers if c.index == ctrl.index and c.name == ctrl.name), None)
            if current is None or zone_index >= len(current.zones) or current.zones[zone_index].leds_count != desired_leds:
                self._sdk_device_idx = None
                self._sdk_last_error = f"OpenRGB header size does not match the map ({desired_leds} LEDs)"
                return None
            self._discovery_due = 0.0
            self._sdk_device_idx = ctrl.index
            self._sdk_resolved_controller = ctrl.name
            self._sdk_target_controller_query = controller_name
            self._sdk_seen_device_list_updates = updates_counter
            self._sdk_last_error = None
            return ctrl.index
        except (OSError, OpenRGBError) as exc:
            self._invalidate_sdk_target_locked()
            self._sdk_last_error = str(exc)
            return None

    def _push_frame_to_sdk(
        self,
        controller_name: str,
        zone_index: int,
        colors: Sequence[RgbColor],
        *,
        expected_epoch: int | None = None,
        fence: bool = False,
    ) -> bool:
        client = self._sdk_client
        if client is None:
            return False
        with self._sdk_lock:
            if expected_epoch is not None:
                with self._lock:
                    if (
                        self._sdk_epoch != expected_epoch
                        or self._mode is not EngineMode.LIVE
                        or self._compositor.blackout_enabled
                    ):
                        return False
            device_idx = self._resolve_sdk_device_locked(controller_name, zone_index)
            if device_idx is None:
                return False
            if expected_epoch is not None:
                with self._lock:
                    if (
                        self._sdk_epoch != expected_epoch
                        or self._mode is not EngineMode.LIVE
                        or self._compositor.blackout_enabled
                    ):
                        return False
            try:
                pushed = bool(
                    client.push_zone_frame(
                        device_idx,
                        zone_index,
                        colors,
                        ensure_direct=True,
                    )
                )
                if pushed and fence and hasattr(client, "get_controller_data"):
                    # Wait for OpenRGB's controller mutex to release after HID write completes
                    # so no server-side frame backlog can ever accumulate at any LED count.
                    client.get_controller_data(device_idx)
            except (OSError, OpenRGBError) as exc:
                self._invalidate_sdk_target_locked()
                self._sdk_last_error = str(exc)
                return False
            if not pushed:
                self._invalidate_sdk_target_locked()
                self._sdk_last_error = getattr(client, "last_error", "SDK push failed")
                return False
            self._sdk_last_error = None
            with self._lock:
                self._sdk_frames_pushed += 1
            return True

    def _push_blackout_to_sdk(
        self,
        controller_name: str,
        zone_index: int,
        total_leds: int,
        *,
        expected_epoch: int | None = None,
    ) -> bool:
        client = self._sdk_client
        if client is None:
            return False
        with self._sdk_lock:
            if expected_epoch is not None:
                with self._lock:
                    if self._sdk_epoch != expected_epoch:
                        return False
            device_idx = self._resolve_sdk_device_locked(controller_name, zone_index)
            if device_idx is None:
                return False
            if expected_epoch is not None:
                with self._lock:
                    if self._sdk_epoch != expected_epoch:
                        return False
            try:
                ok = bool(
                    client.blackout(device_idx, zone_index, total_leds, ensure_direct=True)
                )
                if ok and hasattr(client, "get_controller_data"):
                    client.get_controller_data(device_idx)
                return ok
            except (OSError, OpenRGBError) as exc:
                self._invalidate_sdk_target_locked()
                self._sdk_last_error = str(exc)
                return False

    # ------------------------------------------------------------------
    # Global Engine Controls
    # ------------------------------------------------------------------

    def set_blackout(self, enabled: bool) -> bool:
        """Toggle immediate blackout across compositor preview and connected OpenRGB SDK."""
        flag = require_bool(enabled, "blackout")
        with self._lock:
            self._compositor.set_blackout(flag)
            self._sdk_epoch += 1
            self._pending_sdk_frame = None
            epoch = self._sdk_epoch
            topology = self._topology
            if flag:
                black_buf = (BLACK,) * topology.total_leds
                self._latest_frame = CompositedFrame(
                    preview_colors=black_buf,
                    led_colors=black_buf,
                    winning_layers=(None,) * topology.total_leds,
                    preset_id=self._compositor.preset.id,
                    timestamp=float(self._clock()),
                    blackout=True,
                )
                if self._mode is EngineMode.MAPPER:
                    self._mapper_preview = black_buf
                    self._mapper_state = replace(
                        self._mapper_state,
                        probe_kind="clear",
                        highlighted_indices=(),
                        ring_id=None,
                        start_index=None,
                        end_index=None,
                    )
            controller_name = topology.controller_name
            zone_index = topology.zone_index
            total_leds = topology.total_leds

        if flag:
            self._push_blackout_to_sdk(
                controller_name,
                zone_index,
                total_leds,
                expected_epoch=epoch,
            )
        self._wake_event.set()
        return flag

    def set_master_brightness(self, brightness: float) -> Preset:
        """Update `preset.master_brightness` without resetting layer animation state."""
        with self._lock:
            updated = self._compositor.set_master_brightness(brightness)
            self._dirty = True
            return updated

    def set_gamma(self, gamma: float) -> Preset:
        """Update `preset.gamma` without resetting layer animation state."""
        with self._lock:
            updated = self._compositor.set_gamma(gamma)
            self._dirty = True
            return updated

    def set_fps(self, fps: int) -> Preset:
        """Update `preset.fps` (1..240) without resetting layer animation state."""
        validated = require_int(fps, "fps", min_value=1, max_value=240)
        with self._lock:
            updated = replace(self._compositor.preset, fps=validated)
            self._compositor.set_preset(updated, preserve_matching_layers=True)
            self._dirty = True
        self._wake_event.set()
        return updated

    def set_mode(self, mode: EngineMode | str) -> EngineMode:
        """Switch cleanly between `LIVE` animation and interactive `MAPPER` mode."""
        if isinstance(mode, EngineMode):
            target = mode
        elif isinstance(mode, str):
            try:
                target = EngineMode(mode)
            except ValueError as exc:
                allowed = ", ".join(m.value for m in EngineMode)
                raise ValueError(f"Unsupported engine mode {mode!r}; allowed: {allowed}") from exc
        else:
            raise TypeError(f"mode must be EngineMode or str, got {type(mode).__name__}")

        if target is EngineMode.MAPPER:
            self.enter_mapper()
        else:
            self.exit_mapper()
        return target

    def apply_engine_patch(self, patch: Mapping[str, Any]) -> dict[str, Any]:
        """Atomically validate and apply global engine settings (`master_brightness`, `gamma`, `fps`, `blackout`, `mode`)."""
        if not isinstance(patch, Mapping):
            raise TypeError(f"engine patch must be a mapping, got {type(patch).__name__}")
        allowed_keys = {"master_brightness", "gamma", "fps", "blackout", "mode"}
        unknown = sorted(set(patch.keys()) - allowed_keys)
        if unknown:
            raise ValueError(f"Unknown engine setting(s): {', '.join(unknown)}")
        if not patch:
            raise ValueError("Engine patch must specify at least one setting")

        # Validate every field before mutating any state.
        validated_brightness = (
            require_float(patch["master_brightness"], "master_brightness", min_value=0.0, max_value=1.0)
            if "master_brightness" in patch
            else None
        )
        validated_gamma = (
            require_float(patch["gamma"], "gamma", min_value=0.5, max_value=4.0)
            if "gamma" in patch
            else None
        )
        validated_fps = (
            require_int(patch["fps"], "fps", min_value=1, max_value=240)
            if "fps" in patch
            else None
        )
        validated_blackout = (
            require_bool(patch["blackout"], "blackout")
            if "blackout" in patch
            else None
        )
        validated_mode: EngineMode | None = None
        if "mode" in patch:
            raw_mode = patch["mode"]
            if isinstance(raw_mode, EngineMode):
                validated_mode = raw_mode
            elif isinstance(raw_mode, str):
                try:
                    validated_mode = EngineMode(raw_mode)
                except ValueError as exc:
                    raise ValueError(
                        f"Unsupported engine mode {raw_mode!r}; allowed: live, mapper"
                    ) from exc
            else:
                raise TypeError(f"mode must be str or EngineMode, got {type(raw_mode).__name__}")

        if validated_brightness is not None:
            self.set_master_brightness(validated_brightness)
        if validated_gamma is not None:
            self.set_gamma(validated_gamma)
        if validated_fps is not None:
            self.set_fps(validated_fps)
        if validated_mode is not None:
            self.set_mode(validated_mode)
        if validated_blackout is not None:
            self.set_blackout(validated_blackout)

        return self.get_state()

    # ------------------------------------------------------------------
    # Audio Band Configuration
    # ------------------------------------------------------------------

    def update_bands(self, bands: Sequence[BandConfig | Mapping[str, Any]]) -> Preset:
        """Replace active preset frequency bands and synchronize the audio DSP analyzer."""
        if isinstance(bands, (str, bytes, bytearray)) or not isinstance(bands, Sequence):
            raise TypeError("bands must be a sequence of BandConfig or mappings")
        parsed: list[BandConfig] = []
        for item in bands:
            if isinstance(item, BandConfig):
                parsed.append(item)
            elif isinstance(item, Mapping):
                parsed.append(BandConfig.from_dict(item))
            else:
                raise TypeError(f"Band item must be BandConfig or mapping, got {type(item).__name__}")
        if not parsed:
            raise ValueError("bands must contain at least one BandConfig")

        with self._lock:
            updated = replace(self._compositor.preset, bands=tuple(parsed))
            self._compositor.set_preset(updated, preserve_matching_layers=True)
            if self._audio_capture is not None and hasattr(self._audio_capture, "update_bands"):
                self._audio_capture.update_bands(updated.bands)
            self._dirty = True
            return updated

    def patch_band(self, band_id: str, patch: Mapping[str, Any]) -> BandConfig:
        """Patch parameters on a single configured audio band and synchronize DSP."""
        if not isinstance(patch, Mapping):
            raise TypeError(f"band patch must be a mapping, got {type(patch).__name__}")
        allowed = {"name", "low_hz", "high_hz", "gain", "onset_threshold", "cooldown_ms", "smoothing"}
        unknown = sorted(set(patch.keys()) - allowed)
        if unknown:
            raise ValueError(f"Unknown band field(s): {', '.join(unknown)}")
        if not patch:
            raise ValueError("Band patch must specify at least one field")

        with self._lock:
            current_preset = self._compositor.preset
            existing = current_preset.get_band(band_id)
            merged = existing.to_dict()
            merged.update(patch)
            updated_band = BandConfig.from_dict(merged)
            next_bands = tuple(
                updated_band if b.id == band_id else b for b in current_preset.bands
            )
            self.update_bands(next_bands)
            return updated_band

    # ------------------------------------------------------------------
    # Layer Stack CRUD
    # ------------------------------------------------------------------

    def _generate_layer_id_locked(self, layer_type: str) -> str:
        existing_ids = {layer.id for layer in self._compositor.preset.layers}
        idx = 1
        while True:
            candidate = f"{layer_type}_{idx}"
            if candidate not in existing_ids:
                return candidate
            idx += 1

    def add_layer(
        self,
        layer_spec: LayerSpec | Mapping[str, Any],
        *,
        index: int | None = None,
    ) -> LayerSpec:
        """Validate and insert a new modular layer into the active preset stack."""
        if index is not None:
            index = require_int(index, "index", min_value=0)

        with self._lock:
            current_preset = self._compositor.preset
            if isinstance(layer_spec, LayerSpec):
                spec = layer_spec
            elif isinstance(layer_spec, Mapping):
                raw = dict(layer_spec)
                allowed_layer_keys = {
                    "id",
                    "type",
                    "name",
                    "enabled",
                    "zone_id",
                    "band_id",
                    "color",
                    "secondary_color",
                    "brightness_cap",
                    "blend_mode",
                    "params",
                }
                unknown = sorted(set(raw.keys()) - allowed_layer_keys)
                if unknown:
                    raise ValueError(f"Unknown layer field(s): {', '.join(unknown)}")
                if "type" not in raw or not isinstance(raw["type"], str) or not raw["type"].strip():
                    raise ValueError("Layer specification must include a non-empty 'type'")
                layer_type = raw["type"]
                if not self._registry.has(layer_type):
                    raise ValueError(f"Unknown layer type {layer_type!r}")
                meta = self._registry.get_metadata(layer_type)
                if not raw.get("id"):
                    raw["id"] = self._generate_layer_id_locked(layer_type)
                if not raw.get("name"):
                    raw["name"] = meta.display_name
                if "blend_mode" not in raw:
                    raw["blend_mode"] = meta.default_blend_mode.value
                merged_params = meta.default_params()
                if "params" in raw:
                    if not isinstance(raw["params"], Mapping):
                        raise TypeError("LayerSpec.params must be a mapping")
                    merged_params.update(raw["params"])
                raw["params"] = meta.validate_params(merged_params)
                spec = LayerSpec.from_dict(raw)
            else:
                raise TypeError(
                    f"layer_spec must be LayerSpec or mapping, got {type(layer_spec).__name__}"
                )

            if any(existing.id == spec.id for existing in current_preset.layers):
                raise EngineConflictError(
                    f"Layer {spec.id!r} already exists in preset {current_preset.id!r}"
                )

            validated_params = self._registry.validate_spec(spec)
            spec = replace(spec, params=validated_params)

            layers = list(current_preset.layers)
            if index is None or index >= len(layers):
                layers.append(spec)
            else:
                layers.insert(index, spec)

            updated_preset = replace(current_preset, layers=tuple(layers))
            self._compositor.set_preset(updated_preset, preserve_matching_layers=True)
            self._dirty = True
            return spec

    def update_layer(
        self,
        layer_id: str,
        patch: Mapping[str, Any] | LayerSpec,
    ) -> LayerSpec:
        """Update an existing layer atomically, preserving live animation phase when type matches."""
        with self._lock:
            existing = self._compositor.preset.get_layer(layer_id)
            if isinstance(patch, LayerSpec):
                if patch.id != layer_id:
                    raise ValueError(
                        f"LayerSpec.id {patch.id!r} does not match target layer_id {layer_id!r}"
                    )
                validated_params = self._registry.validate_spec(patch)
                candidate = replace(patch, params=validated_params)
            elif isinstance(patch, Mapping):
                allowed = {
                    "type",
                    "name",
                    "enabled",
                    "zone_id",
                    "band_id",
                    "color",
                    "secondary_color",
                    "brightness_cap",
                    "blend_mode",
                    "params",
                }
                unknown = sorted(set(patch.keys()) - allowed)
                if unknown:
                    raise ValueError(f"Unknown layer field(s): {', '.join(unknown)}")
                merged = existing.to_dict()
                target_type = patch.get("type", existing.type)
                if not isinstance(target_type, str) or not self._registry.has(target_type):
                    raise ValueError(f"Unknown layer type {target_type!r}")
                meta = self._registry.get_metadata(target_type)

                for key in (
                    "type",
                    "name",
                    "enabled",
                    "zone_id",
                    "band_id",
                    "color",
                    "secondary_color",
                    "brightness_cap",
                    "blend_mode",
                ):
                    if key in patch:
                        merged[key] = patch[key]

                if target_type != existing.type:
                    base_params = meta.default_params()
                    if "params" in patch:
                        if not isinstance(patch["params"], Mapping):
                            raise TypeError("LayerSpec.params must be a mapping")
                        base_params.update(patch["params"])
                    merged["params"] = meta.validate_params(base_params)
                elif "params" in patch:
                    if not isinstance(patch["params"], Mapping):
                        raise TypeError("LayerSpec.params must be a mapping")
                    combined = dict(existing.params)
                    combined.update(patch["params"])
                    merged["params"] = meta.validate_params(combined)

                candidate = LayerSpec.from_dict(merged)
            else:
                raise TypeError(f"patch must be mapping or LayerSpec, got {type(patch).__name__}")

            self._compositor.update_layer(candidate)
            self._dirty = True
            return candidate

    def remove_layer(self, layer_id: str) -> Preset:
        """Remove a layer from the active preset stack."""
        with self._lock:
            current = self._compositor.preset
            current.get_layer(layer_id)  # Raises KeyError if missing.
            remaining = tuple(layer for layer in current.layers if layer.id != layer_id)
            updated = replace(current, layers=remaining)
            self._compositor.set_preset(updated, preserve_matching_layers=True)
            self._dirty = True
            return updated

    def reorder_layers(self, layer_ids: Sequence[str]) -> Preset:
        """Reorder layers in the active preset according to an exact permutation of layer IDs."""
        if isinstance(layer_ids, (str, bytes, bytearray)) or not isinstance(layer_ids, Sequence):
            raise TypeError("layer_ids must be a sequence of layer ID strings")
        requested = list(layer_ids)
        if not all(isinstance(item, str) for item in requested):
            raise TypeError("layer_ids items must be strings")

        with self._lock:
            current = self._compositor.preset
            by_id = {layer.id: layer for layer in current.layers}
            if len(requested) != len(by_id) or set(requested) != set(by_id.keys()):
                raise ValueError(
                    "layer_ids must be an exact permutation of active preset layer IDs"
                )
            reordered = tuple(by_id[lid] for lid in requested)
            updated = replace(current, layers=reordered)
            self._compositor.set_preset(updated, preserve_matching_layers=True)
            self._dirty = True
            return updated

    # ------------------------------------------------------------------
    # Preset Management
    # ------------------------------------------------------------------

    def list_presets(self) -> list[dict[str, Any]]:
        """Return lightweight summaries for all presets stored on disk."""
        with self._lock:
            active_id = self._compositor.preset.id
            summaries: list[dict[str, Any]] = []
            for preset_id in self._preset_store.list_ids():
                try:
                    preset = self._preset_store.load(preset_id)
                except Exception:
                    continue
                colors: list[str] = []
                for layer in preset.layers:
                    if not layer.enabled:
                        continue
                    hex_c = layer.color.to_hex()
                    if hex_c not in colors:
                        colors.append(hex_c)
                    if len(colors) >= 3:
                        break
                if not colors:
                    for layer in preset.layers[:3]:
                        hex_c = layer.color.to_hex()
                        if hex_c not in colors:
                            colors.append(hex_c)
                summaries.append(
                    {
                        "id": preset.id,
                        "name": preset.name,
                        "description": preset.description,
                        "layer_count": len(preset.layers),
                        "fps": preset.fps,
                        "colors": colors,
                        "active": preset.id == active_id,
                    }
                )
            return summaries

    def get_stored_preset(self, preset_id: str) -> Preset:
        """Load a saved preset from disk (or return active preset if matching and unsaved)."""
        safe_id = validate_preset_id(preset_id)
        with self._lock:
            if self._preset_store.exists(safe_id):
                return self._preset_store.load(safe_id)
            if self._compositor.preset.id == safe_id:
                return self._compositor.preset
            raise FileNotFoundError(f"Preset {safe_id!r} not found")

    def activate_preset(self, preset_id: str) -> Preset:
        """Load a preset from `PresetStore`, apply it live, and synchronize DSP bands."""
        safe_id = validate_preset_id(preset_id)
        with self._lock:
            preset = self._preset_store.load(safe_id)
            self._compositor.set_preset(preset, preserve_matching_layers=False)
            if (
                preset.bands
                and self._audio_capture is not None
                and hasattr(self._audio_capture, "update_bands")
            ):
                self._audio_capture.update_bands(preset.bands)
            self._dirty = False
            self._wake_event.set()
            self._persist_session()
            return preset

    def save_preset(
        self,
        preset: Preset | Mapping[str, Any] | None = None,
        *,
        preset_id: str | None = None,
        activate: bool = True,
    ) -> Preset:
        """Persist a preset (defaulting to the active preset) atomically to `PresetStore`."""
        require_bool(activate, "activate")
        safe_target_id = None if preset_id is None else validate_preset_id(preset_id)

        with self._lock:
            if preset is None:
                candidate = self._compositor.preset
                if safe_target_id is not None and candidate.id != safe_target_id:
                    candidate = replace(candidate, id=safe_target_id)
            elif isinstance(preset, Preset):
                candidate = preset
                if safe_target_id is not None and candidate.id != safe_target_id:
                    raise ValueError(
                        f"Preset id {candidate.id!r} does not match path id {safe_target_id!r}"
                    )
            elif isinstance(preset, Mapping):
                # Support saving current active preset with metadata overrides (name/description)
                # OR full preset JSON replacement, rejecting unknown keys and mismatched IDs consistently.
                raw = dict(preset)
                allowed_preset_keys = {
                    "schema_version",
                    "id",
                    "name",
                    "description",
                    "gamma",
                    "master_brightness",
                    "fps",
                    "bands",
                    "layers",
                }
                unknown = sorted(set(raw.keys()) - allowed_preset_keys)
                if unknown:
                    raise ValueError(f"Unknown preset field(s): {', '.join(unknown)}")
                if safe_target_id is not None and "id" in raw and raw["id"] != safe_target_id:
                    raise ValueError(
                        f"Preset id {raw['id']!r} does not match path id {safe_target_id!r}"
                    )
                if "layers" not in raw and "bands" not in raw and safe_target_id is not None:
                    base = self._compositor.preset.to_dict()
                    base.update(raw)
                    base["id"] = safe_target_id
                    candidate = Preset.from_dict(base)
                else:
                    if safe_target_id is not None:
                        raw["id"] = safe_target_id
                    candidate = Preset.from_dict(raw)
            else:
                raise TypeError(f"preset must be Preset, mapping, or None, got {type(preset).__name__}")

            self._preset_store.save(candidate)
            if activate or candidate.id == self._compositor.preset.id:
                preserve = candidate.id == self._compositor.preset.id
                self._compositor.set_preset(candidate, preserve_matching_layers=preserve)
                if (
                    candidate.bands
                    and self._audio_capture is not None
                    and hasattr(self._audio_capture, "update_bands")
                ):
                    self._audio_capture.update_bands(candidate.bands)
                self._dirty = False
            self._wake_event.set()
            if activate or candidate.id == self._compositor.preset.id:
                self._persist_session()
            return candidate

    def duplicate_preset(
        self,
        source_id: str,
        new_id: str,
        *,
        new_name: str | None = None,
        overwrite: bool = False,
        activate: bool = False,
    ) -> Preset:
        """Duplicate an existing preset (preserving live edits when cloning the active preset)."""
        require_bool(overwrite, "overwrite")
        require_bool(activate, "activate")
        safe_src = validate_preset_id(source_id)
        safe_new = validate_preset_id(new_id)

        with self._lock:
            if not overwrite and self._preset_store.exists(safe_new):
                raise EngineConflictError(f"Preset {safe_new!r} already exists")
            if self._compositor.preset.id == safe_src:
                src = self._compositor.preset
                cloned_name = f"{src.name} (Copy)" if new_name is None else new_name
                cloned = replace(src, id=safe_new, name=cloned_name)
                self._preset_store.save(cloned)
            elif self._preset_store.exists(safe_src):
                cloned = self._preset_store.duplicate(
                    safe_src,
                    safe_new,
                    new_name=new_name,
                    overwrite=overwrite,
                )
            else:
                raise FileNotFoundError(f"Source preset {safe_src!r} not found")

            if activate:
                self._compositor.set_preset(cloned, preserve_matching_layers=False)
                if (
                    cloned.bands
                    and self._audio_capture is not None
                    and hasattr(self._audio_capture, "update_bands")
                ):
                    self._audio_capture.update_bands(cloned.bands)
                self._dirty = False
                self._wake_event.set()
                self._persist_session()
            return cloned

    def delete_preset(self, preset_id: str) -> bool:
        """Delete a stored preset from disk."""
        safe_id = validate_preset_id(preset_id)
        with self._lock:
            deleted = self._preset_store.delete(safe_id, missing_ok=False)
            if self._compositor.preset.id == safe_id:
                self._dirty = True
            return deleted

    def import_preset(
        self,
        data: Mapping[str, Any],
        *,
        overwrite: bool = True,
        activate: bool = False,
    ) -> Preset:
        """Validate and import a JSON preset dictionary into `PresetStore`."""
        require_bool(overwrite, "overwrite")
        require_bool(activate, "activate")
        if not isinstance(data, Mapping):
            raise TypeError(f"import_preset expects mapping, got {type(data).__name__}")
        preset = Preset.from_dict(data)
        validate_preset_id(preset.id)
        with self._lock:
            if not overwrite and self._preset_store.exists(preset.id):
                raise EngineConflictError(f"Preset {preset.id!r} already exists")
            return self.save_preset(preset, activate=activate)

    # ------------------------------------------------------------------
    # Interactive LED Ring Mapper & Topology Persistence
    # ------------------------------------------------------------------

    def enter_mapper(self) -> dict[str, Any]:
        """Pause LIVE animation and enter interactive LED Ring Mapper mode."""
        with self._lock:
            topology = self._topology
            black_buf = (BLACK,) * topology.total_leds
            self._mode = EngineMode.MAPPER
            self._sdk_epoch += 1
            epoch = self._sdk_epoch
            self._mapper_preview = black_buf
            self._mapper_state = MapperState(
                active=True,
                probe_kind="clear",
                highlighted_indices=(),
                probe_color=WHITE,
                background_color=BLACK,
                sdk_pushed=False,
            )
            self._latest_frame = CompositedFrame(
                preview_colors=black_buf,
                led_colors=black_buf,
                winning_layers=(None,) * topology.total_leds,
                preset_id=self._compositor.preset.id,
                timestamp=float(self._clock()),
                blackout=self._compositor.blackout_enabled,
            )
            controller_name = topology.controller_name
            zone_index = topology.zone_index
            total_leds = topology.total_leds

        pushed = self._push_blackout_to_sdk(
            controller_name,
            zone_index,
            total_leds,
            expected_epoch=epoch,
        )
        with self._lock:
            if self._sdk_epoch == epoch:
                self._mapper_state = replace(self._mapper_state, sdk_pushed=pushed)
            result = self._mapper_state.to_dict()
            result["preview_colors"] = [c.to_hex() for c in self._mapper_preview]
        self._wake_event.set()
        return result

    def exit_mapper(self) -> dict[str, Any]:
        """Leave MAPPER mode cleanly and resume LIVE audio-reactive animation."""
        with self._lock:
            self._mode = EngineMode.LIVE
            self._sdk_epoch += 1
            self._mapper_state = MapperState(active=False)
            self._mapper_preview = (BLACK,) * self._topology.total_leds
            self._last_step_ts = float(self._clock())
        self._wake_event.set()
        return {"mode": EngineMode.LIVE.value}

    def probe_mapper(
        self,
        *,
        mode: str,
        led_index: int | None = None,
        start_index: int | None = None,
        end_index: int | None = None,
        indices: Sequence[int] | None = None,
        ring_id: str | None = None,
        color: RgbColor | str = WHITE,
        background: RgbColor | str = BLACK,
        block_size: int | None = None,
        block_colors: Sequence[RgbColor | str] | None = None,
    ) -> dict[str, Any]:
        """Highlight LEDs in MAPPER mode on both preview buffer and OpenRGB SDK.

        `blocks` mode ("Find my fans") paints consecutive `block_size` LED blocks in
        distinct `block_colors` (default `FAN_FINDER_COLORS`) to reveal physical chain order.
        """
        if not isinstance(mode, str) or not mode.strip():
            raise ValueError("probe mode must be a non-empty string")
        kind = mode.strip().lower()
        probe_color = RgbColor.parse(color)
        bg_color = RgbColor.parse(background)

        with self._lock:
            topology = self._topology
            total_leds = topology.total_leds
            resolved_indices: tuple[int, ...] = ()
            resolved_ring_id: str | None = None
            resolved_start: int | None = None
            resolved_end: int | None = None
            resolved_block_size: int | None = None
            resolved_block_colors: tuple[RgbColor, ...] = ()

            if kind == "single":
                if led_index is None:
                    raise ValueError("led_index is required for single probe mode")
                idx = require_int(led_index, "led_index", min_value=0, max_value=total_leds - 1)
                resolved_indices = (idx,)
            elif kind == "range":
                if start_index is None or end_index is None:
                    raise ValueError("start_index and end_index are required for range probe mode")
                start = require_int(start_index, "start_index", min_value=0, max_value=total_leds - 1)
                end = require_int(end_index, "end_index", min_value=start, max_value=total_leds - 1)
                resolved_start = start
                resolved_end = end
                resolved_indices = tuple(range(start, end + 1))
            elif kind == "indices":
                if indices is None or isinstance(indices, (str, bytes, bytearray)):
                    raise ValueError("indices sequence is required for indices probe mode")
                validated: list[int] = []
                for item in indices:
                    validated.append(
                        require_int(item, "indices[]", min_value=0, max_value=total_leds - 1)
                    )
                resolved_indices = tuple(dict.fromkeys(validated))
            elif kind == "ring":
                if not isinstance(ring_id, str) or not ring_id.strip():
                    raise ValueError("ring_id is required for ring probe mode")
                ring = topology.get_ring(ring_id)
                resolved_ring_id = ring.id
                resolved_indices = logical_order(ring)
            elif kind == "blocks":
                resolved_block_size = require_int(
                    DEFAULT_FAN_FINDER_BLOCK if block_size is None else block_size,
                    "block_size",
                    min_value=1,
                    max_value=total_leds,
                )
                if block_colors is None:
                    resolved_block_colors = FAN_FINDER_COLORS
                else:
                    if isinstance(block_colors, (str, bytes, bytearray)):
                        raise ValueError("block_colors must be a sequence of colors")
                    resolved_block_colors = tuple(RgbColor.parse(c) for c in block_colors)
                    if not resolved_block_colors:
                        raise ValueError("block_colors must contain at least one color")
                    if len(resolved_block_colors) > _MAX_FAN_FINDER_COLORS:
                        raise ValueError(f"block_colors supports at most {_MAX_FAN_FINDER_COLORS} colors")
                resolved_indices = ()
            elif kind in {"clear", "blackout"}:
                kind = "clear"
                resolved_indices = ()
            else:
                raise ValueError(
                    f"Unsupported mapper probe mode {mode!r}; allowed: single, range, indices, ring, blocks, clear"
                )

            if kind == "blocks" and resolved_block_size is not None:
                preview = _build_block_buffer(total_leds, resolved_block_size, resolved_block_colors)
            else:
                preview = _build_probe_buffer(total_leds, resolved_indices, probe_color, bg_color)
            self._mode = EngineMode.MAPPER
            self._sdk_epoch += 1
            epoch = self._sdk_epoch
            self._mapper_preview = preview
            self._mapper_state = MapperState(
                active=True,
                probe_kind=kind,
                highlighted_indices=resolved_indices,
                probe_color=probe_color,
                background_color=bg_color,
                ring_id=resolved_ring_id,
                start_index=resolved_start,
                end_index=resolved_end,
                sdk_pushed=False,
                block_size=resolved_block_size,
                block_colors=resolved_block_colors,
            )
            self._latest_frame = CompositedFrame(
                preview_colors=preview,
                led_colors=preview,
                winning_layers=(None,) * total_leds,
                preset_id=self._compositor.preset.id,
                timestamp=float(self._clock()),
                blackout=self._compositor.blackout_enabled,
            )
            controller_name = topology.controller_name
            zone_index = topology.zone_index

        sdk_pushed = self._push_mapper_probe_to_sdk(
            controller_name=controller_name,
            zone_index=zone_index,
            total_leds=total_leds,
            kind=kind,
            resolved_indices=resolved_indices,
            start_index=resolved_start,
            end_index=resolved_end,
            probe_color=probe_color,
            bg_color=bg_color,
            expected_epoch=epoch,
            frame=preview,
        )

        with self._lock:
            if self._sdk_epoch == epoch:
                self._mapper_state = replace(self._mapper_state, sdk_pushed=sdk_pushed)
            payload = self._mapper_state.to_dict()
            payload["preview_colors"] = [c.to_hex() for c in self._mapper_preview]
        self._wake_event.set()
        return payload

    def _push_mapper_probe_to_sdk(
        self,
        *,
        controller_name: str,
        zone_index: int,
        total_leds: int,
        kind: str,
        resolved_indices: tuple[int, ...],
        start_index: int | None,
        end_index: int | None,
        probe_color: RgbColor,
        bg_color: RgbColor,
        expected_epoch: int | None = None,
        frame: Sequence[RgbColor] | None = None,
    ) -> bool:
        client = self._sdk_client
        if client is None:
            return False
        with self._sdk_lock:
            if expected_epoch is not None:
                with self._lock:
                    if self._sdk_epoch != expected_epoch or self._mode is not EngineMode.MAPPER:
                        return False
            device_idx = self._resolve_sdk_device_locked(controller_name, zone_index)
            if device_idx is None:
                return False
            if expected_epoch is not None:
                with self._lock:
                    if self._sdk_epoch != expected_epoch or self._mode is not EngineMode.MAPPER:
                        return False
            try:
                if kind == "clear":
                    ok = bool(client.blackout(device_idx, zone_index, total_leds, ensure_direct=True))
                elif kind == "blocks" and frame is not None:
                    ok = bool(client.push_zone_frame(device_idx, zone_index, frame, ensure_direct=True))
                elif kind == "single" and len(resolved_indices) == 1:
                    ok = bool(
                        client.highlight_single_led(
                            device_idx,
                            zone_index,
                            total_leds,
                            resolved_indices[0],
                            color=probe_color,
                            background=bg_color,
                            ensure_direct=True,
                        )
                    )
                elif kind == "range" and start_index is not None and end_index is not None:
                    ok = bool(
                        client.highlight_range(
                            device_idx,
                            zone_index,
                            total_leds,
                            start_index,
                            end_index,
                            color=probe_color,
                            background=bg_color,
                            inclusive=True,
                            ensure_direct=True,
                        )
                    )
                else:
                    ok = bool(
                        client.highlight_indices(
                            device_idx,
                            zone_index,
                            total_leds,
                            resolved_indices,
                            color=probe_color,
                            background=bg_color,
                            ensure_direct=True,
                        )
                    )
            except (OSError, OpenRGBError) as exc:
                self._invalidate_sdk_target_locked()
                self._sdk_last_error = str(exc)
                return False
            if not ok:
                self._invalidate_sdk_target_locked()
                self._sdk_last_error = getattr(client, "last_error", "SDK probe push failed")
                return False
            self._sdk_last_error = None
            return True

    def set_topology(
        self,
        topology: Topology | Mapping[str, Any],
        *,
        persist: bool = True,
    ) -> Topology:
        """Validate, apply, and optionally atomically persist an updated `Topology`."""
        require_bool(persist, "persist")
        if isinstance(topology, Topology):
            parsed = topology
        elif isinstance(topology, Mapping):
            parsed = Topology.from_dict(topology)
        else:
            raise TypeError(f"topology must be Topology or mapping, got {type(topology).__name__}")

        if persist:
            save_topology(parsed, self._topology_path)

        with self._lock:
            prev = self._topology
            self._topology = parsed
            self._sdk_epoch += 1
            valid_indices = tuple(
                idx for idx in self._mapper_state.highlighted_indices if 0 <= idx < parsed.total_leds
            )
            if self._mapper_state.probe_kind == "blocks" and self._mapper_state.block_colors:
                self._mapper_preview = _build_block_buffer(
                    parsed.total_leds,
                    min(self._mapper_state.block_size or DEFAULT_FAN_FINDER_BLOCK, parsed.total_leds),
                    self._mapper_state.block_colors,
                )
            else:
                self._mapper_preview = _build_probe_buffer(
                    parsed.total_leds,
                    valid_indices,
                    self._mapper_state.probe_color,
                    self._mapper_state.background_color,
                )
            if self._mode is EngineMode.MAPPER:
                self._mapper_state = replace(self._mapper_state, highlighted_indices=valid_indices)
                self._latest_frame = CompositedFrame(
                    preview_colors=self._mapper_preview,
                    led_colors=self._mapper_preview,
                    winning_layers=(None,) * parsed.total_leds,
                    preset_id=self._compositor.preset.id,
                    timestamp=float(self._clock()),
                    blackout=self._compositor.blackout_enabled,
                )
            else:
                black_buf = (BLACK,) * parsed.total_leds
                if len(self._latest_frame.preview_colors) != parsed.total_leds:
                    self._latest_frame = CompositedFrame(
                        preview_colors=black_buf,
                        led_colors=black_buf,
                        winning_layers=(None,) * parsed.total_leds,
                        preset_id=self._compositor.preset.id,
                        timestamp=float(self._clock()),
                        blackout=self._compositor.blackout_enabled,
                    )
            target_changed = (
                prev.controller_name != parsed.controller_name
                or prev.zone_index != parsed.zone_index
                or prev.total_leds != parsed.total_leds
            )

        if target_changed:
            with self._sdk_lock:
                self._invalidate_sdk_target_locked()

        self._wake_event.set()
        return parsed

    def apply_halo2_layout(
        self,
        fan_count: int,
        *,
        controller_name: str | None = None,
        zone_index: int | None = None,
        total_leds: int | None = None,
        persist: bool = True,
    ) -> Topology:
        """Build and apply a sequential Cooler Master MF120 Halo2 multi-fan topology."""
        with self._lock:
            current = self._topology
        resolved_controller = (
            current.controller_name if controller_name is None else controller_name
        )
        resolved_zone = current.zone_index if zone_index is None else zone_index
        topo = create_multi_halo2_topology(
            fan_count=fan_count,
            total_leds=total_leds,
            controller_name=resolved_controller,
            zone_index=resolved_zone,
        )
        return self.set_topology(topo, persist=persist)

    # ------------------------------------------------------------------
    # Audio Sink Monitor Discovery & Live Switching
    # ------------------------------------------------------------------

    def list_audio_sources(self) -> list[dict[str, Any]]:
        """List available read-only PipeWire output sink monitor sources."""
        return list_monitor_sources()

    def set_audio_device(self, device: str) -> dict[str, Any]:
        """Switch audio capture to a validated read-only sink monitor device."""
        validated = validate_monitor_device(device)
        with self._lock:
            capture = self._audio_capture
            if capture is not None and hasattr(capture, "set_device"):
                capture.set_device(validated)
            self._persist_session()
            return self._audio_status_dict()

    # ------------------------------------------------------------------
    # Thread-Safe State & Telemetry Snapshots
    # ------------------------------------------------------------------

    def _audio_status_dict(self) -> dict[str, Any]:
        capture = self._audio_capture
        if capture is None:
            return {
                "enabled": False,
                "state": CaptureState.STOPPED.value,
                "device": None,
                "frames_processed": 0,
                "reconnect_count": 0,
                "last_error": None,
                "is_running": False,
                "source_connected": False,
            }
        stats = capture.stats()
        return {
            "enabled": True,
            "state": stats.state.value if isinstance(stats.state, Enum) else str(stats.state),
            "device": stats.device,
            "frames_processed": stats.frames_processed,
            "reconnect_count": stats.reconnect_count,
            "last_error": stats.last_error,
            "is_running": stats.is_running,
            "source_connected": self._latest_audio_frame.source_connected,
        }

    def _sdk_status_dict(self, *, include_controllers: bool = False) -> dict[str, Any]:
        client = self._sdk_client
        if client is None:
            out: dict[str, Any] = {
                "enabled": False,
                "state": ConnectionState.OFFLINE.value,
                "connected": False,
                "host": None,
                "port": None,
                "protocol_version": 0,
                "device_idx": None,
                "controller_name": None,
                "last_error": None,
            }
            if include_controllers:
                out["controllers"] = []
            return out

        conn_state = getattr(client, "connection_state", ConnectionState.OFFLINE)
        connected = bool(getattr(client, "is_connected", False))
        client_err = getattr(client, "last_error", None)
        out = {
            "enabled": True,
            "state": conn_state.value if isinstance(conn_state, Enum) else str(conn_state),
            "connected": connected,
            "host": getattr(client, "host", DEFAULT_HOST),
            "port": getattr(client, "port", DEFAULT_PORT),
            "protocol_version": getattr(client, "protocol_version", 0),
            "device_idx": self._sdk_device_idx if connected else None,
            "controller_name": self._sdk_resolved_controller if connected else None,
            "last_error": self._sdk_last_error or client_err,
        }
        if include_controllers:
            out["controllers"] = list(self._sdk_controllers_summary)
        return out

    def get_telemetry(self) -> dict[str, Any]:
        """Return a fast, thread-safe JSON-serializable real-time telemetry frame."""
        now = float(self._clock())
        with self._lock:
            preset = self._compositor.preset
            audio_frame = self._latest_audio_frame
            comp_frame = self._latest_frame
            mode = self._mode
            blackout = self._compositor.blackout_enabled
            fps_measured = round(self._fps_measured, 1)
            mapper_dict = self._mapper_state.to_dict()
            preview_hex = comp_frame.to_preview_hex()
            winners = list(comp_frame.winning_layers)

            bands_payload: dict[str, dict[str, Any]] = {}
            for band_cfg in preset.bands:
                sig = audio_frame.band(band_cfg.id)
                last_hit = self._last_onset_at.get(band_cfg.id, -math.inf)
                hit_recent = sig.onset or ((now - last_hit) <= self._onset_hold_s)
                bands_payload[band_cfg.id] = {
                    "band_id": band_cfg.id,
                    "level": round(sig.level, 4),
                    "raw_energy": round(sig.raw_energy, 6),
                    "baseline": round(sig.baseline, 6),
                    "flux": round(sig.flux, 6),
                    "onset": sig.onset,
                    "onset_strength": round(sig.onset_strength, 4),
                    "hit_recent": hit_recent,
                }

            audio_status = self._audio_status_dict()
            audio_status["is_silent"] = audio_frame.is_silent
            audio_status["rms"] = round(audio_frame.rms, 4)
            audio_status["peak"] = round(audio_frame.peak, 4)
            audio_status["sequence"] = audio_frame.sequence

            sdk_status = self._sdk_status_dict(include_controllers=False)

            return {
                "type": "telemetry",
                "timestamp": now,
                "mode": mode.value,
                "blackout": blackout,
                "preset_id": preset.id,
                "fps_target": preset.fps,
                "fps_measured": fps_measured,
                "master_brightness": preset.master_brightness,
                "gamma": preset.gamma,
                "audio": audio_status,
                "sdk": sdk_status,
                "bands": bands_payload,
                "preview_colors": preview_hex,
                "winning_layers": winners,
                "mapper": mapper_dict,
            }

    def get_state(self) -> dict[str, Any]:
        """Return the complete engine state snapshot for Web UI bootstrap & REST sync."""
        with self._lock:
            preset = self._compositor.preset
            topology = self._topology
            warnings = list(check_preset_topology(preset, topology))
            presets_summary = self.list_presets()
            telemetry = self.get_telemetry()
            return {
                "schema_version": SCHEMA_VERSION,
                "mode": self._mode.value,
                "running": self.is_running,
                "blackout": self._compositor.blackout_enabled,
                "dirty": self._dirty,
                "fps_target": preset.fps,
                "fps_measured": telemetry["fps_measured"],
                "master_brightness": preset.master_brightness,
                "gamma": preset.gamma,
                "frames_rendered": self._frames_rendered,
                "sdk_frames_pushed": self._sdk_frames_pushed,
                "preset": preset.to_dict(),
                "presets": presets_summary,
                "topology": topology.to_dict(),
                "topology_path": str(self._topology_path),
                "topology_warnings": warnings,
                "layer_types": self._registry.describe_all(),
                "blend_modes": [m.value for m in BlendMode],
                "mapper": self._mapper_state.to_dict(),
                "audio": telemetry["audio"],
                "sdk": self._sdk_status_dict(include_controllers=True),
                "telemetry": telemetry,
            }
