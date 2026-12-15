"""Read-only PipeWire sink monitor audio capture and resilient background reader.

Enforces Ultra Kernel #2 (Zero Audio Hijacking): capture attaches strictly to
PipeWire's output sink monitor (``@DEFAULT_MONITOR@`` or explicit ``*.monitor``
sink monitor sources). Microphone inputs and Bluetooth HFP/HSP headset profile
triggers are forbidden and rejected prior to spawning any subprocess.
"""

from __future__ import annotations

import array
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import Enum
import math
import os
import select
import subprocess
import sys
import threading
import time
from typing import Any, Final, Protocol, runtime_checkable

from openrgb_ring_synth.audio.dsp import (
    DEFAULT_FFT_SIZE,
    DEFAULT_MAX_SAMPLE_AMPLITUDE,
    DEFAULT_SAMPLE_RATE,
    AnalyzerConfig,
    MultiBandAnalyzer,
    SampleRingBuffer,
)
from openrgb_ring_synth.models import AudioFrame, BandConfig

DEFAULT_MONITOR_DEVICE: Final[str] = "@DEFAULT_MONITOR@"
DEFAULT_CHANNELS: Final[int] = 2
DEFAULT_HOP_SIZE: Final[int] = 512
DEFAULT_LATENCY_MS: Final[int] = 15
DEFAULT_CLIENT_NAME: Final[str] = "openrgb-ring-synth"
DEFAULT_STREAM_NAME: Final[str] = "sink-monitor"
_FLOAT32_BYTES: Final[int] = 4
_FORBIDDEN_INPUT_PREFIXES: Final[tuple[str, ...]] = (
    "alsa_input.",
    "bluez_input.",
    "input.",
)


class CaptureState(str, Enum):
    """Lifecycle states reported by ``PipeWireMonitorCapture``."""

    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    RECONNECTING = "reconnecting"
    ERROR = "error"


def _validate_int_range(
    value: int,
    name: str,
    *,
    min_value: int,
    max_value: int | None = None,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an int, got {type(value).__name__}")
    if value < min_value:
        raise ValueError(f"{name} must be >= {min_value}, got {value}")
    if max_value is not None and value > max_value:
        raise ValueError(f"{name} must be <= {max_value}, got {value}")
    return value


def _validate_positive_float(
    value: float,
    name: str,
    *,
    min_value: float | None = None,
    max_value: float | None = None,
    exclusive_min: float | None = None,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number, got {type(value).__name__}")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite, got {value!r}")
    if exclusive_min is not None and result <= exclusive_min:
        raise ValueError(f"{name} must be > {exclusive_min}, got {result}")
    if min_value is not None and result < min_value:
        raise ValueError(f"{name} must be >= {min_value}, got {result}")
    if max_value is not None and result > max_value:
        raise ValueError(f"{name} must be <= {max_value}, got {result}")
    return result


def _validate_cli_token(value: str, name: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{name} must be a non-empty string")
    if value.startswith("-") or any(ch.isspace() or not ch.isprintable() for ch in value):
        raise ValueError(
            f"{name} contains disallowed whitespace, non-printable chars, or leading '-': {value!r}"
        )
    return value


def _validate_executable(value: str, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a str, got {type(value).__name__}")
    if not value or value != value.strip():
        raise ValueError(f"{name} must be a non-empty trimmed command path, got {value!r}")
    if value.startswith("-") or any(ch.isspace() or not ch.isprintable() for ch in value):
        raise ValueError(
            f"{name} contains disallowed whitespace, non-printable chars, or leading '-': {value!r}"
        )
    return value


def validate_monitor_device(device: str) -> str:
    """Enforce read-only output sink monitor targeting (Zero Audio Hijacking invariant).

    Permits strictly ``@DEFAULT_MONITOR@`` or an explicit PipeWire/PulseAudio sink
    monitor source ending with ``.monitor`` (excluding input-prefixed sources).
    Rejects empty devices, ``@DEFAULT_SOURCE@``, ``@DEFAULT_SINK@``, microphone input
    names, whitespace, non-printable characters, and leading-dash flags.
    """
    if not isinstance(device, str):
        raise TypeError(f"Capture device must be a str, got {type(device).__name__}")
    if not device:
        raise ValueError(
            "Empty capture device is forbidden because parec defaults to @DEFAULT_SOURCE@ "
            "(microphone). Use '@DEFAULT_MONITOR@' or an explicit '<sink>.monitor' device."
        )
    if any(ch.isspace() or not ch.isprintable() for ch in device):
        raise ValueError(
            f"Capture device contains invalid whitespace or non-printable characters: {device!r}"
        )
    if device.startswith("-"):
        raise ValueError(f"Capture device must not start with '-': {device!r}")
    if device == DEFAULT_MONITOR_DEVICE:
        return device
    if (
        device.endswith(".monitor")
        and len(device) > len(".monitor")
        and not device.startswith("@")
        and not device.lower().startswith(_FORBIDDEN_INPUT_PREFIXES)
    ):
        return device
    raise ValueError(
        f"Refusing non-monitor audio device {device!r}: only '{DEFAULT_MONITOR_DEVICE}' or "
        "an explicit '<sink>.monitor' output monitor source is allowed (never a microphone source)."
    )


def _clean_monitor_label(description: str, device: str) -> str:
    text = description.strip()
    if text.lower().startswith("monitor of "):
        text = text[len("Monitor of ") :].strip()
    return text or device


def parse_pactl_monitor_sources(
    sources_text: str,
    *,
    default_sink: str | None = None,
) -> list[dict[str, Any]]:
    """Parse ``pactl list sources`` output into validated read-only monitor entries.

    Microphone inputs (``Monitor of Sink: n/a`` or anything rejected by
    ``validate_monitor_device``) are strictly excluded. Always returns
    ``@DEFAULT_MONITOR@`` first.
    """
    entries: list[dict[str, Any]] = []
    default_friendly: str | None = None
    default_sink_clean = default_sink.strip() if isinstance(default_sink, str) else ""

    blocks: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    for raw_line in sources_text.splitlines():
        line = raw_line.strip()
        if line.startswith("Source #"):
            if current is not None:
                blocks.append(current)
            current = {}
            continue
        if current is None or ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        if key in ("Name", "Description", "State", "Monitor of Sink"):
            current[key] = value.strip()
    if current is not None:
        blocks.append(current)

    for block in blocks:
        name = block.get("Name", "")
        monitor_of = block.get("Monitor of Sink", "")
        if not name or not monitor_of or monitor_of.lower() == "n/a":
            continue
        try:
            validated = validate_monitor_device(name)
        except (TypeError, ValueError):
            continue
        label = _clean_monitor_label(block.get("Description", ""), validated)
        state = block.get("State", "UNKNOWN").upper()
        is_default = bool(default_sink_clean) and (
            monitor_of == default_sink_clean or validated == f"{default_sink_clean}.monitor"
        )
        if is_default:
            default_friendly = label
        entries.append(
            {
                "device": validated,
                "label": label,
                "state": state,
                "is_default": is_default,
            }
        )

    default_label = (
        f"System Default Output ({default_friendly})"
        if default_friendly
        else "System Default Output"
    )
    result: list[dict[str, Any]] = [
        {
            "device": DEFAULT_MONITOR_DEVICE,
            "label": default_label,
            "state": "DEFAULT",
            "is_default": True,
        }
    ]
    result.extend(entries)
    return result


def list_monitor_sources(
    *,
    pactl_executable: str = "pactl",
    timeout_s: float = 2.0,
) -> list[dict[str, Any]]:
    """Query PipeWire/PulseAudio for available read-only output sink monitor sources."""
    exe = _validate_executable(pactl_executable, "pactl_executable")
    timeout = _validate_positive_float(timeout_s, "timeout_s", exclusive_min=0.0, max_value=15.0)

    default_sink: str | None = None
    try:
        info = subprocess.run(
            [exe, "info"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=timeout,
            check=False,
        )
        if info.returncode == 0:
            for line in info.stdout.splitlines():
                if line.strip().startswith("Default Sink:"):
                    default_sink = line.split(":", 1)[1].strip()
                    break
    except (OSError, subprocess.SubprocessError):
        pass

    try:
        proc = subprocess.run(
            [exe, "list", "sources"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode == 0:
            return parse_pactl_monitor_sources(proc.stdout, default_sink=default_sink)
    except (OSError, subprocess.SubprocessError):
        pass

    return parse_pactl_monitor_sources("", default_sink=default_sink)


def build_parec_command(
    *,
    device: str = DEFAULT_MONITOR_DEVICE,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    channels: int = DEFAULT_CHANNELS,
    latency_ms: int = DEFAULT_LATENCY_MS,
    executable: str = "parec",
    client_name: str = DEFAULT_CLIENT_NAME,
    stream_name: str = DEFAULT_STREAM_NAME,
) -> tuple[str, ...]:
    """Build a validated read-only PipeWire sink monitor ``parec`` argument tuple."""
    validated_device = validate_monitor_device(device)
    sr = _validate_int_range(sample_rate, "sample_rate", min_value=8000, max_value=192000)
    ch = _validate_int_range(channels, "channels", min_value=1, max_value=2)
    lat = _validate_int_range(latency_ms, "latency_ms", min_value=1, max_value=500)
    exe = _validate_executable(executable, "executable")
    client = _validate_cli_token(client_name, "client_name")
    stream = _validate_cli_token(stream_name, "stream_name")

    return (
        exe,
        "--raw",
        "--format=float32le",
        f"--rate={sr}",
        f"--channels={ch}",
        f"--device={validated_device}",
        f"--latency-msec={lat}",
        f"--client-name={client}",
        f"--stream-name={stream}",
    )


def _sanitize_sample(value: float, limit: float, neg_limit: float) -> float:
    if not math.isfinite(value):
        return 0.0
    if value > limit:
        return limit
    if value < neg_limit:
        return neg_limit
    return value


def decode_pcm_float32_to_mono(
    raw: bytes | bytearray | memoryview,
    channels: int = DEFAULT_CHANNELS,
    *,
    max_amplitude: float = DEFAULT_MAX_SAMPLE_AMPLITUDE,
) -> list[float]:
    """Decode little-endian ``float32le`` PCM bytes into sanitized, amplitude-bounded mono floats."""
    ch = _validate_int_range(channels, "channels", min_value=1, max_value=2)
    limit = _validate_positive_float(
        max_amplitude, "max_amplitude", exclusive_min=0.0, max_value=1e6
    )
    neg_limit = -limit
    frame_bytes = _FLOAT32_BYTES * ch
    n_bytes = len(raw)
    if n_bytes == 0:
        return []
    if n_bytes % frame_bytes != 0:
        raise ValueError(
            f"PCM byte length {n_bytes} is not aligned to frame size {frame_bytes} "
            f"(float32le x {ch}ch)"
        )

    samples = array.array("f")
    samples.frombytes(raw)
    if sys.byteorder != "little":
        samples.byteswap()

    if ch == 1:
        return [_sanitize_sample(val, limit, neg_limit) for val in samples]

    return [
        0.5 * (_sanitize_sample(left, limit, neg_limit) + _sanitize_sample(right, limit, neg_limit))
        for left, right in zip(samples[0::2], samples[1::2])
    ]


@runtime_checkable
class PcmStream(Protocol):
    """Minimal PCM byte stream interface enabling deterministic offline testing."""

    def read(self, size: int) -> bytes: ...

    def close(self) -> None: ...


class SubprocessPcmStream:
    """Managed child-process PCM reader with guaranteed non-zombie teardown."""

    def __init__(
        self,
        command: Sequence[str],
        *,
        terminate_timeout_s: float = 0.5,
    ) -> None:
        if isinstance(command, (str, bytes, bytearray)) or not command:
            raise ValueError("SubprocessPcmStream requires a non-empty command sequence")
        cmd_list = [str(arg) for arg in command]
        self._terminate_timeout_s = _validate_positive_float(
            terminate_timeout_s, "terminate_timeout_s", exclusive_min=0.0
        )
        self._lock = threading.Lock()
        self._closed = False
        self._last_stderr = ""
        self._proc: subprocess.Popen[bytes] = subprocess.Popen(
            cmd_list,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            close_fds=True,
        )

    @property
    def pid(self) -> int:
        return self._proc.pid

    @property
    def returncode(self) -> int | None:
        return self._proc.poll()

    @property
    def last_stderr(self) -> str:
        with self._lock:
            return self._last_stderr

    def wait_readable(self, timeout_s: float) -> bool:
        """Wait up to ``timeout_s`` for stdout to become readable or EOF."""
        stdout = self._proc.stdout
        if stdout is None or stdout.closed:
            return True
        if self._proc.poll() is not None:
            return True
        try:
            fd = stdout.fileno()
            ready, _, _ = select.select([fd], [], [], max(0.0, timeout_s))
            return bool(ready) or self._proc.poll() is not None
        except (ValueError, OSError):
            return True

    def read(self, size: int) -> bytes:
        """Read up to ``size`` available bytes from child stdout without over-blocking."""
        stdout = self._proc.stdout
        if stdout is None or stdout.closed:
            return b""
        try:
            fd = stdout.fileno()
        except (ValueError, OSError):
            return b""
        while True:
            try:
                return os.read(fd, size)
            except InterruptedError:
                continue
            except OSError:
                return b""

    def interrupt(self) -> None:
        """Signal the child process to terminate promptly without racing on fd close."""
        proc = self._proc
        if proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

    def close(self) -> None:
        """Terminate, kill if needed, reap child process, and close pipes cleanly."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            proc = self._proc

        try:
            if proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass
                try:
                    proc.wait(timeout=self._terminate_timeout_s)
                except subprocess.TimeoutExpired:
                    try:
                        proc.kill()
                    except OSError:
                        pass
                    try:
                        proc.wait(timeout=1.0)
                    except subprocess.TimeoutExpired:
                        pass
            else:
                try:
                    proc.wait(timeout=0.1)
                except subprocess.TimeoutExpired:
                    pass

            if proc.stderr is not None and not proc.stderr.closed:
                try:
                    err_bytes = proc.stderr.read(4096)
                    if err_bytes:
                        with self._lock:
                            self._last_stderr = err_bytes.decode("utf-8", errors="replace").strip()
                except OSError:
                    pass
        finally:
            if proc.stdout is not None and not proc.stdout.closed:
                try:
                    proc.stdout.close()
                except OSError:
                    pass
            if proc.stderr is not None and not proc.stderr.closed:
                try:
                    proc.stderr.close()
                except OSError:
                    pass


@dataclass(frozen=True)
class CaptureConfig:
    """Validated configuration for ``PipeWireMonitorCapture``."""

    device: str = DEFAULT_MONITOR_DEVICE
    sample_rate: int = DEFAULT_SAMPLE_RATE
    channels: int = DEFAULT_CHANNELS
    fft_size: int = DEFAULT_FFT_SIZE
    hop_size: int = DEFAULT_HOP_SIZE
    latency_ms: int = DEFAULT_LATENCY_MS
    executable: str = "parec"
    client_name: str = DEFAULT_CLIENT_NAME
    stream_name: str = DEFAULT_STREAM_NAME
    reconnect_initial_delay_s: float = 0.25
    reconnect_max_delay_s: float = 5.0
    reconnect_backoff_factor: float = 2.0
    read_timeout_s: float = 0.05
    silence_emit_interval_s: float = 0.1
    max_sample_amplitude: float = DEFAULT_MAX_SAMPLE_AMPLITUDE

    def __post_init__(self) -> None:
        validated_device = validate_monitor_device(self.device)
        sr = _validate_int_range(self.sample_rate, "CaptureConfig.sample_rate", min_value=8000, max_value=192000)
        ch = _validate_int_range(self.channels, "CaptureConfig.channels", min_value=1, max_value=2)
        fft_size = _validate_int_range(self.fft_size, "CaptureConfig.fft_size", min_value=8)
        if (fft_size & (fft_size - 1)) != 0:
            raise ValueError(f"CaptureConfig.fft_size must be a power of two >= 8, got {fft_size}")
        hop = _validate_int_range(self.hop_size, "CaptureConfig.hop_size", min_value=1, max_value=fft_size)
        lat = _validate_int_range(self.latency_ms, "CaptureConfig.latency_ms", min_value=1, max_value=500)
        exe = _validate_executable(self.executable, "CaptureConfig.executable")
        client = _validate_cli_token(self.client_name, "CaptureConfig.client_name")
        stream = _validate_cli_token(self.stream_name, "CaptureConfig.stream_name")

        init_delay = _validate_positive_float(
            self.reconnect_initial_delay_s, "CaptureConfig.reconnect_initial_delay_s", exclusive_min=0.0
        )
        max_delay = _validate_positive_float(
            self.reconnect_max_delay_s, "CaptureConfig.reconnect_max_delay_s", min_value=init_delay
        )
        factor = _validate_positive_float(
            self.reconnect_backoff_factor, "CaptureConfig.reconnect_backoff_factor", min_value=1.0
        )
        read_timeout = _validate_positive_float(
            self.read_timeout_s, "CaptureConfig.read_timeout_s", exclusive_min=0.0
        )
        silence_interval = _validate_positive_float(
            self.silence_emit_interval_s, "CaptureConfig.silence_emit_interval_s", exclusive_min=0.0
        )
        max_amp = _validate_positive_float(
            self.max_sample_amplitude,
            "CaptureConfig.max_sample_amplitude",
            exclusive_min=0.0,
            max_value=1e6,
        )

        object.__setattr__(self, "device", validated_device)
        object.__setattr__(self, "sample_rate", sr)
        object.__setattr__(self, "channels", ch)
        object.__setattr__(self, "fft_size", fft_size)
        object.__setattr__(self, "hop_size", hop)
        object.__setattr__(self, "latency_ms", lat)
        object.__setattr__(self, "executable", exe)
        object.__setattr__(self, "client_name", client)
        object.__setattr__(self, "stream_name", stream)
        object.__setattr__(self, "reconnect_initial_delay_s", init_delay)
        object.__setattr__(self, "reconnect_max_delay_s", max_delay)
        object.__setattr__(self, "reconnect_backoff_factor", factor)
        object.__setattr__(self, "read_timeout_s", read_timeout)
        object.__setattr__(self, "silence_emit_interval_s", silence_interval)
        object.__setattr__(self, "max_sample_amplitude", max_amp)

    @property
    def frame_bytes(self) -> int:
        return _FLOAT32_BYTES * self.channels

    @property
    def hop_bytes(self) -> int:
        return self.hop_size * self.frame_bytes


@dataclass(frozen=True)
class CaptureStats:
    """Thread-safe observability snapshot of ``PipeWireMonitorCapture``."""

    state: CaptureState
    device: str
    frames_processed: int
    reconnect_count: int
    last_error: str | None
    is_running: bool


class PipeWireMonitorCapture:
    """Threaded read-only PipeWire sink monitor capture feeding ``MultiBandAnalyzer``.

    Supports deterministic offline operation via ``stream_factory`` injection or
    synchronous ``feed_pcm_bytes()``, automatic exponential-backoff reconnect on
    subprocess EOF/errors/sink switches, and guaranteed subprocess cleanup on ``stop()``.
    """

    def __init__(
        self,
        config: CaptureConfig | None = None,
        *,
        analyzer: MultiBandAnalyzer | None = None,
        bands: Sequence[BandConfig] | None = None,
        stream_factory: Callable[[tuple[str, ...]], PcmStream] | None = None,
        clock: Callable[[], float] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
        on_frame: Callable[[AudioFrame], None] | None = None,
    ) -> None:
        if analyzer is not None and bands is not None:
            raise ValueError("Specify either analyzer or bands, not both")

        cfg = CaptureConfig() if config is None else config
        if analyzer is not None:
            if analyzer.sample_rate != cfg.sample_rate or analyzer.fft_size != cfg.fft_size:
                raise ValueError(
                    "Provided analyzer (sample_rate=%d, fft_size=%d) does not match "
                    "CaptureConfig (sample_rate=%d, fft_size=%d)"
                    % (analyzer.sample_rate, analyzer.fft_size, cfg.sample_rate, cfg.fft_size)
                )
            resolved_analyzer = analyzer
        else:
            resolved_analyzer = MultiBandAnalyzer(
                bands=bands,
                config=AnalyzerConfig(
                    sample_rate=cfg.sample_rate,
                    fft_size=cfg.fft_size,
                    default_hop_size=cfg.hop_size,
                    max_sample_amplitude=cfg.max_sample_amplitude,
                ),
                clock=clock,
            )

        self._config: CaptureConfig = cfg
        self._analyzer: MultiBandAnalyzer = resolved_analyzer
        self._stream_factory: Callable[[tuple[str, ...]], PcmStream] = (
            SubprocessPcmStream if stream_factory is None else stream_factory
        )
        self._clock: Callable[[], float] = time.monotonic if clock is None else clock
        self._sleep_fn: Callable[[float], None] | None = sleep_fn
        self._on_frame: Callable[[AudioFrame], None] | None = on_frame

        self._lock = threading.RLock()
        self._pipeline_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._reconfigure_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._active_stream: PcmStream | None = None

        self._residual = bytearray()
        self._ring = SampleRingBuffer(cfg.fft_size)
        self._pending_samples: int = 0

        self._state: CaptureState = CaptureState.STOPPED
        self._frames_processed: int = 0
        self._reconnect_count: int = 0
        self._last_error: str | None = None
        self._latest_frame: AudioFrame = AudioFrame.silent(
            timestamp=float(self._clock()),
            sample_rate=cfg.sample_rate,
            band_ids=resolved_analyzer.band_ids,
            source_connected=False,
            sequence=0,
        )

    @property
    def config(self) -> CaptureConfig:
        return self._config

    @property
    def analyzer(self) -> MultiBandAnalyzer:
        return self._analyzer

    def command(self) -> tuple[str, ...]:
        """Return the validated read-only monitor capture command tuple."""
        with self._lock:
            cfg = self._config
        return build_parec_command(
            device=cfg.device,
            sample_rate=cfg.sample_rate,
            channels=cfg.channels,
            latency_ms=cfg.latency_ms,
            executable=cfg.executable,
            client_name=cfg.client_name,
            stream_name=cfg.stream_name,
        )

    def set_device(self, device: str) -> str:
        """Switch capture to another validated read-only output sink monitor source."""
        validated = validate_monitor_device(device)
        stream: PcmStream | None = None
        with self._lock:
            if self._config.device == validated:
                return validated
            self._config = replace(self._config, device=validated)
            self._last_error = None
            stream = self._active_stream
            running = self._thread is not None and self._thread.is_alive()
            if running:
                self._reconfigure_event.set()
                self._wake_event.set()

        if stream is not None:
            interrupt = getattr(stream, "interrupt", None)
            try:
                if callable(interrupt):
                    interrupt()
                else:
                    stream.close()
            except Exception:
                pass
        return validated

    def update_bands(self, bands: Sequence[BandConfig]) -> None:
        """Thread-safely update active frequency bands at runtime."""
        self._analyzer.update_bands(bands)

    def latest_frame(self) -> AudioFrame:
        """Return the most recent ``AudioFrame`` snapshot (thread-safe)."""
        with self._lock:
            return self._latest_frame

    def stats(self) -> CaptureStats:
        """Return a thread-safe snapshot of capture lifecycle state and counters."""
        with self._lock:
            thread_alive = self._thread is not None and self._thread.is_alive()
            return CaptureStats(
                state=self._state,
                device=self._config.device,
                frames_processed=self._frames_processed,
                reconnect_count=self._reconnect_count,
                last_error=self._last_error,
                is_running=thread_alive and not self._stop_event.is_set(),
            )

    def start(self) -> None:
        """Start the background PipeWire monitor reader thread (idempotent)."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            with self._pipeline_lock:
                self._residual.clear()
                self._ring.clear()
                self._pending_samples = 0
                self._analyzer.reset(keep_sequence=True)
            self._stop_event.clear()
            self._reconfigure_event.clear()
            self._wake_event.clear()
            self._state = CaptureState.STARTING
            self._last_error = None
            thread = threading.Thread(
                target=self._reader_loop,
                name="openrgb-ring-synth-audio-capture",
                daemon=True,
            )
            self._thread = thread
            thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        """Stop the background reader and terminate any child capture process cleanly."""
        self._stop_event.set()
        self._wake_event.set()
        with self._lock:
            stream = self._active_stream
            thread = self._thread

        if stream is not None:
            interrupt = getattr(stream, "interrupt", None)
            try:
                if callable(interrupt):
                    interrupt()
                else:
                    stream.close()
            except Exception:
                pass

        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)

        # Belt-and-suspenders close if any stream handle remains attached
        with self._lock:
            lingering = self._active_stream
            self._active_stream = None
            if thread is None or not thread.is_alive():
                self._thread = None
            self._state = CaptureState.STOPPED

        if lingering is not None:
            try:
                lingering.close()
            except Exception:
                pass

    def __enter__(self) -> PipeWireMonitorCapture:
        self.start()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.stop()

    def feed_pcm_bytes(
        self,
        raw: bytes | bytearray | memoryview,
        *,
        timestamp: float | None = None,
        source_connected: bool = True,
    ) -> list[AudioFrame]:
        """Synchronously ingest ``float32le`` PCM bytes through downmix, ring buffer, and DSP.

        Preserves partial-frame byte residuals across calls and emits one ``AudioFrame``
        per completed ``hop_size`` step.
        """
        if not raw:
            return []

        cfg = self._config
        frame_bytes = cfg.frame_bytes
        hop_size = cfg.hop_size
        hop_dt = hop_size / float(cfg.sample_rate)

        with self._pipeline_lock:
            self._residual.extend(raw)
            usable = len(self._residual) - (len(self._residual) % frame_bytes)
            if usable == 0:
                return []

            chunk_bytes = bytes(self._residual[:usable])
            del self._residual[:usable]

            mono_samples = decode_pcm_float32_to_mono(
                chunk_bytes,
                channels=cfg.channels,
                max_amplitude=cfg.max_sample_amplitude,
            )
            total_mono = len(mono_samples)
            if total_mono == 0:
                return []

            total_after = self._pending_samples + total_mono
            num_hops = total_after // hop_size
            if num_hops == 0:
                self._ring.extend(mono_samples)
                self._pending_samples = total_after
                return []

            end_ts = float(self._clock()) if timestamp is None else float(timestamp)
            emitted: list[AudioFrame] = []
            cursor = 0
            hop_index = 0

            while cursor < total_mono:
                needed = hop_size - self._pending_samples
                remaining = total_mono - cursor
                take = needed if remaining >= needed else remaining
                self._ring.extend(mono_samples[cursor : cursor + take])
                cursor += take
                self._pending_samples += take

                if self._pending_samples >= hop_size:
                    self._pending_samples -= hop_size
                    frame_ts = end_ts - (num_hops - 1 - hop_index) * hop_dt
                    hop_index += 1
                    frame = self._analyzer.analyze(
                        self._ring.snapshot(),
                        timestamp=frame_ts,
                        source_connected=source_connected,
                    )
                    self._publish_frame(frame)
                    emitted.append(frame)

            return emitted

    def _emit_idle_silence_hop(self, timestamp: float) -> AudioFrame:
        with self._pipeline_lock:
            self._ring.extend([0.0] * self._config.hop_size)
            frame = self._analyzer.analyze(
                self._ring.snapshot(),
                timestamp=timestamp,
                source_connected=True,
            )
        self._publish_frame(frame)
        return frame

    def _reset_pipeline_and_publish_disconnect(self, reason: str) -> None:
        with self._pipeline_lock:
            self._residual.clear()
            self._ring.clear()
            self._pending_samples = 0
            self._analyzer.reset(keep_sequence=True)
            disconnected_frame = self._analyzer.silent_frame(
                timestamp=float(self._clock()),
                source_connected=False,
            )

        with self._lock:
            self._latest_frame = disconnected_frame
            self._last_error = reason
            if not self._stop_event.is_set():
                self._state = CaptureState.RECONNECTING
                self._reconnect_count += 1

        self._invoke_callback(disconnected_frame)

    def _publish_frame(self, frame: AudioFrame) -> None:
        with self._lock:
            self._latest_frame = frame
            self._frames_processed += 1
        self._invoke_callback(frame)

    def _invoke_callback(self, frame: AudioFrame) -> None:
        cb = self._on_frame
        if cb is None:
            return
        try:
            cb(frame)
        except Exception as exc:
            with self._lock:
                self._last_error = f"on_frame callback error: {exc}"

    def _wait_backoff(self, delay_s: float) -> None:
        if self._stop_event.is_set() or self._reconfigure_event.is_set():
            return
        if self._sleep_fn is not None:
            self._sleep_fn(delay_s)
        else:
            self._wake_event.wait(delay_s)

    def _reader_loop(self) -> None:
        cfg = self._config
        read_chunk_bytes = max(cfg.hop_bytes, 4096)
        backoff = cfg.reconnect_initial_delay_s

        while not self._stop_event.is_set():
            self._reconfigure_event.clear()
            self._wake_event.clear()
            cmd = self.command()
            stream: PcmStream | None = None
            received_bytes = False
            try:
                stream = self._stream_factory(cmd)
                with self._lock:
                    self._active_stream = stream
                    if not self._stop_event.is_set():
                        self._state = CaptureState.RUNNING
                last_activity_ts = float(self._clock())
                wait_readable = getattr(stream, "wait_readable", None)

                while not self._stop_event.is_set() and not self._reconfigure_event.is_set():
                    if callable(wait_readable):
                        if not wait_readable(cfg.read_timeout_s):
                            now = float(self._clock())
                            if now - last_activity_ts >= cfg.silence_emit_interval_s:
                                self._emit_idle_silence_hop(now)
                                last_activity_ts = now
                            continue

                    chunk = stream.read(read_chunk_bytes)
                    if not chunk:
                        if self._stop_event.is_set() or self._reconfigure_event.is_set():
                            break
                        raise EOFError("Audio monitor stream closed (EOF)")

                    if not received_bytes:
                        received_bytes = True
                        backoff = cfg.reconnect_initial_delay_s
                        with self._lock:
                            self._last_error = None
                            if not self._stop_event.is_set():
                                self._state = CaptureState.RUNNING

                    now = float(self._clock())
                    last_activity_ts = now
                    self.feed_pcm_bytes(chunk, timestamp=now, source_connected=True)

                if self._reconfigure_event.is_set() and not self._stop_event.is_set():
                    backoff = cfg.reconnect_initial_delay_s
                    with self._pipeline_lock:
                        self._residual.clear()
                        self._ring.clear()
                        self._pending_samples = 0
                        self._analyzer.reset(keep_sequence=True)
                    continue

            except Exception as exc:
                if self._stop_event.is_set():
                    break
                if self._reconfigure_event.is_set():
                    backoff = cfg.reconnect_initial_delay_s
                    continue
                err_detail = ""
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
                    err_detail = str(getattr(stream, "last_stderr", "") or "")
                    with self._lock:
                        if self._active_stream is stream:
                            self._active_stream = None
                    stream = None

                reason = f"{exc}: {err_detail}" if err_detail else str(exc)
                self._reset_pipeline_and_publish_disconnect(reason)
                if self._stop_event.is_set():
                    break
                self._wait_backoff(backoff)
                backoff = min(cfg.reconnect_max_delay_s, backoff * cfg.reconnect_backoff_factor)
            finally:
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
                    with self._lock:
                        if self._active_stream is stream:
                            self._active_stream = None

        with self._lock:
            self._state = CaptureState.STOPPED


__all__ = [
    "CaptureConfig",
    "CaptureState",
    "CaptureStats",
    "DEFAULT_CHANNELS",
    "DEFAULT_CLIENT_NAME",
    "DEFAULT_HOP_SIZE",
    "DEFAULT_LATENCY_MS",
    "DEFAULT_MONITOR_DEVICE",
    "DEFAULT_STREAM_NAME",
    "PcmStream",
    "PipeWireMonitorCapture",
    "SubprocessPcmStream",
    "build_parec_command",
    "decode_pcm_float32_to_mono",
    "list_monitor_sources",
    "parse_pactl_monitor_sources",
    "validate_monitor_device",
]
