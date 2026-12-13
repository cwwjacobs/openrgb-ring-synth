"""Pure-Python 48 kHz real FFT and configurable multi-band transient onset DSP.

Zero external runtime dependencies (Python standard library only). Uses half-size
complex packing for fast radix-2 real FFT execution (< 5 ms for 2048 samples),
Parseval-calibrated per-band RMS energy, adaptive AGC normalization, and
rolling-baseline positive spectral-flux onset detection with cooldown gating.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
import math
import threading
import time
from typing import Final

from openrgb_ring_synth.models import (
    AudioFrame,
    BandConfig,
    BandSignal,
    default_band_configs,
)

DEFAULT_SAMPLE_RATE: Final[int] = 48000
DEFAULT_FFT_SIZE: Final[int] = 2048
DEFAULT_MAX_SAMPLE_AMPLITUDE: Final[float] = 16.0
DEFAULT_AGC_MAX_REFERENCE: Final[float] = 1.0
_SUPPORTED_WINDOWS: Final[frozenset[str]] = frozenset({"hann", "rect"})


def _is_power_of_two(value: int) -> bool:
    return value > 0 and (value & (value - 1)) == 0


def _validate_positive_int(value: int, name: str, *, min_value: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an int, got {type(value).__name__}")
    if value < min_value:
        raise ValueError(f"{name} must be >= {min_value}, got {value}")
    return value


def _validate_finite_float(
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


class RealFFT:
    """Fast pure-Python radix-2 real-input FFT with precomputed window and twiddles.

    Packs ``N`` real input samples into an ``N/2``-point complex sequence
    ``z[m] = x[2m] + j * x[2m + 1]``, runs an iterative Cooley-Tukey radix-2 FFT
    on ``M = N/2`` complex points, and unpacks the ``N/2 + 1`` positive-frequency
    bins via conjugate symmetry.
    """

    def __init__(self, size: int = DEFAULT_FFT_SIZE, *, window: str = "hann") -> None:
        size = _validate_positive_int(size, "RealFFT.size", min_value=8)
        if not _is_power_of_two(size):
            raise ValueError(f"RealFFT.size must be a power of two >= 8, got {size}")
        if not isinstance(window, str) or window not in _SUPPORTED_WINDOWS:
            allowed = ", ".join(sorted(_SUPPORTED_WINDOWS))
            raise ValueError(f"Unsupported window {window!r}; expected one of: {allowed}")

        self._size: int = size
        self._half_size: int = size // 2
        self._quarter_size: int = self._half_size // 2
        self._window_name: str = window

        if window == "hann":
            # Periodic Hann window for spectral analysis (exact sum = N/2, power sum = 3N/8)
            two_pi_over_n = 2.0 * math.pi / size
            win = tuple(0.5 * (1.0 - math.cos(two_pi_over_n * i)) for i in range(size))
        else:
            win = tuple(1.0 for _ in range(size))

        self._window: tuple[float, ...] = win
        self._window_sum: float = sum(win)
        self._window_power_sum: float = sum(w * w for w in win)

        # Bit-reversal permutation for M = N/2 complex points, folded with window weights
        m = self._half_size
        bits = m.bit_length() - 1
        bitrev = [int(f"{i:0{bits}b}"[::-1], 2) for i in range(m)]
        self._pack_table: tuple[tuple[int, int, float, float], ...] = tuple(
            (2 * r, 2 * r + 1, win[2 * r], win[2 * r + 1]) for r in bitrev
        )

        # Stage twiddle factors W_stage^k for stages starting at size = 8 up to M
        stage_twiddles: list[tuple[complex, ...]] = []
        stage_size = 8
        while stage_size <= m:
            half = stage_size >> 1
            angle = -2.0 * math.pi / stage_size
            stage_twiddles.append(
                tuple(complex(math.cos(angle * k), math.sin(angle * k)) for k in range(half))
            )
            stage_size <<= 1
        self._stage_twiddles: tuple[tuple[complex, ...], ...] = tuple(stage_twiddles)

        # Folded unpack twiddles: (-0.5j) * W_N^k for k = 0 .. M/2 - 1
        # Since O[k] = -0.5j * (Z[k] - Z*[M-k]), W_N^k * O[k] = (-0.5j * W_N^k) * (Z[k] - Z*[M-k]).
        unpack_twiddles: list[complex] = []
        for k in range(self._quarter_size):
            ang = -2.0 * math.pi * k / size
            w_nk = complex(math.cos(ang), math.sin(ang))
            unpack_twiddles.append(w_nk * -0.5j)
        self._unpack_twiddles: tuple[complex, ...] = tuple(unpack_twiddles)

    @property
    def size(self) -> int:
        return self._size

    @property
    def num_bins(self) -> int:
        return self._half_size + 1

    @property
    def window_name(self) -> str:
        return self._window_name

    @property
    def window(self) -> tuple[float, ...]:
        return self._window

    @property
    def window_sum(self) -> float:
        return self._window_sum

    @property
    def window_power_sum(self) -> float:
        return self._window_power_sum

    def _compute_half_complex_fft(self, samples: Sequence[float]) -> list[complex]:
        if len(samples) != self._size:
            raise ValueError(f"RealFFT expected {self._size} samples, got {len(samples)}")

        m = self._half_size
        # Pack windowed real samples into M bit-reversed complex points
        z = [
            complex(samples[ie] * we, samples[io] * wo)
            for ie, io, we, wo in self._pack_table
        ]

        # Stage 1 (butterfly size 2, twiddle = 1)
        for i in range(0, m, 2):
            a = z[i]
            b = z[i + 1]
            z[i] = a + b
            z[i + 1] = a - b

        # Stage 2 (butterfly size 4, twiddles = 1, -j)
        for i in range(0, m, 4):
            a0 = z[i]
            b0 = z[i + 2]
            a1 = z[i + 1]
            b1 = z[i + 3]
            jb1 = complex(b1.imag, -b1.real)
            z[i] = a0 + b0
            z[i + 2] = a0 - b0
            z[i + 1] = a1 + jb1
            z[i + 3] = a1 - jb1

        # Remaining stages (size 8 .. M)
        stage_size = 8
        for tw in self._stage_twiddles:
            half = stage_size >> 1
            for start in range(0, m, stage_size):
                mid = start + half
                for k in range(half):
                    a = z[start + k]
                    b = z[mid + k] * tw[k]
                    z[start + k] = a + b
                    z[mid + k] = a - b
            stage_size <<= 1

        return z

    def rfft(self, samples: Sequence[float]) -> list[complex]:
        """Compute the ``N/2 + 1`` positive-frequency complex FFT bins of windowed real input."""
        z = self._compute_half_complex_fft(samples)
        m = self._half_size
        quarter = self._quarter_size
        utw = self._unpack_twiddles

        bins: list[complex] = [0j] * (m + 1)
        z0 = z[0]
        bins[0] = complex(z0.real + z0.imag, 0.0)
        bins[m] = complex(z0.real - z0.imag, 0.0)
        bins[quarter] = z[quarter].conjugate()

        for k in range(1, quarter):
            zk = z[k]
            zmk = z[m - k].conjugate()
            even = 0.5 * (zk + zmk)
            term = utw[k] * (zk - zmk)
            bins[k] = even + term
            bins[m - k] = (even - term).conjugate()

        return bins

    def magnitudes(self, samples: Sequence[float]) -> list[float]:
        """Compute raw FFT bin magnitudes ``|X[0 .. N/2]|`` for windowed real input."""
        z = self._compute_half_complex_fft(samples)
        m = self._half_size
        quarter = self._quarter_size
        utw = self._unpack_twiddles

        mags: list[float] = [0.0] * (m + 1)
        z0 = z[0]
        mags[0] = abs(z0.real + z0.imag)
        mags[m] = abs(z0.real - z0.imag)
        mags[quarter] = abs(z[quarter])

        for k in range(1, quarter):
            zk = z[k]
            zmk = z[m - k].conjugate()
            even = 0.5 * (zk + zmk)
            term = utw[k] * (zk - zmk)
            mags[k] = abs(even + term)
            mags[m - k] = abs(even - term)

        return mags

    def bin_frequencies(self, sample_rate: int = DEFAULT_SAMPLE_RATE) -> list[float]:
        """Return center frequencies in Hz for bins ``0 .. N/2``."""
        sr = _validate_positive_int(sample_rate, "sample_rate", min_value=1)
        step = sr / self._size
        return [k * step for k in range(self.num_bins)]

    def band_bin_range(
        self,
        low_hz: float,
        high_hz: float,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
    ) -> tuple[int, int]:
        """Map ``[low_hz, high_hz]`` to an inclusive FFT bin range ``(start_bin, end_bin)``.

        Excludes DC bin 0 whenever ``low_hz > 0``. Returns an empty range ``(1, 0)`` if
        ``low_hz`` is at or above Nyquist. Narrow bands that fall between adjacent bin
        centers resolve to the nearest non-DC bin so they remain responsive.
        """
        sr = _validate_positive_int(sample_rate, "sample_rate", min_value=1)
        low = _validate_finite_float(low_hz, "low_hz", min_value=0.0)
        high = _validate_finite_float(high_hz, "high_hz", exclusive_min=low)

        nyquist = sr * 0.5
        if low >= nyquist:
            return (1, 0)

        bin_hz = sr / self._size
        eff_high = min(high, nyquist)
        min_bin = 1 if low > 0.0 else 0
        start_bin = max(min_bin, math.ceil(low / bin_hz))
        end_bin = min(self._half_size, math.floor(eff_high / bin_hz))

        if start_bin > end_bin:
            center_bin = round(((low + eff_high) * 0.5) / bin_hz)
            nearest = max(min_bin, min(self._half_size, center_bin))
            return (nearest, nearest)

        return (start_bin, end_bin)


class SampleRingBuffer:
    """Fixed-capacity mono sample ring buffer backing overlapping FFT windows."""

    def __init__(self, capacity: int = DEFAULT_FFT_SIZE) -> None:
        cap = _validate_positive_int(capacity, "SampleRingBuffer.capacity", min_value=1)
        self._capacity: int = cap
        self._buffer: deque[float] = deque((0.0 for _ in range(cap)), maxlen=cap)
        self._samples_written: int = 0

    @property
    def capacity(self) -> int:
        return self._capacity

    @property
    def samples_written(self) -> int:
        return self._samples_written

    def extend(self, samples: Sequence[float]) -> None:
        if not samples:
            return
        self._buffer.extend(samples)
        self._samples_written += len(samples)

    def snapshot(self) -> list[float]:
        """Return a chronological copy of the latest ``capacity`` samples."""
        return list(self._buffer)

    def clear(self) -> None:
        self._buffer.clear()
        self._buffer.extend(0.0 for _ in range(self._capacity))
        self._samples_written = 0


@dataclass(frozen=True)
class AnalyzerConfig:
    """Tuning parameters for ``MultiBandAnalyzer``."""

    sample_rate: int = DEFAULT_SAMPLE_RATE
    fft_size: int = DEFAULT_FFT_SIZE
    window: str = "hann"
    noise_floor: float = 1e-4
    onset_min_energy: float = 0.005
    agc_min_reference: float = 0.08
    agc_max_reference: float = DEFAULT_AGC_MAX_REFERENCE
    agc_decay_s: float = 2.5
    baseline_window_s: float = 0.35
    default_hop_size: int = 512
    sidelobe_rejection: float = 0.035
    sidelobe_guard_bins: int = 3
    max_sample_amplitude: float = DEFAULT_MAX_SAMPLE_AMPLITUDE

    def __post_init__(self) -> None:
        sr = _validate_positive_int(self.sample_rate, "AnalyzerConfig.sample_rate", min_value=1)
        fft_size = _validate_positive_int(self.fft_size, "AnalyzerConfig.fft_size", min_value=8)
        if not _is_power_of_two(fft_size):
            raise ValueError(f"AnalyzerConfig.fft_size must be a power of two >= 8, got {fft_size}")
        if self.window not in _SUPPORTED_WINDOWS:
            raise ValueError(f"Unsupported window {self.window!r}")
        noise_floor = _validate_finite_float(self.noise_floor, "AnalyzerConfig.noise_floor", min_value=0.0)
        onset_min = _validate_finite_float(
            self.onset_min_energy, "AnalyzerConfig.onset_min_energy", exclusive_min=0.0
        )
        agc_min = _validate_finite_float(
            self.agc_min_reference, "AnalyzerConfig.agc_min_reference", exclusive_min=0.0
        )
        agc_max = _validate_finite_float(
            self.agc_max_reference, "AnalyzerConfig.agc_max_reference", min_value=agc_min
        )
        agc_decay = _validate_finite_float(
            self.agc_decay_s, "AnalyzerConfig.agc_decay_s", exclusive_min=0.0
        )
        baseline_win = _validate_finite_float(
            self.baseline_window_s, "AnalyzerConfig.baseline_window_s", exclusive_min=0.0
        )
        hop = _validate_positive_int(self.default_hop_size, "AnalyzerConfig.default_hop_size", min_value=1)
        sidelobe = _validate_finite_float(
            self.sidelobe_rejection, "AnalyzerConfig.sidelobe_rejection", min_value=0.0
        )
        guard_bins = _validate_positive_int(
            self.sidelobe_guard_bins, "AnalyzerConfig.sidelobe_guard_bins", min_value=0
        )
        max_amp = _validate_finite_float(
            self.max_sample_amplitude,
            "AnalyzerConfig.max_sample_amplitude",
            exclusive_min=0.0,
            max_value=1e6,
        )

        object.__setattr__(self, "sample_rate", sr)
        object.__setattr__(self, "fft_size", fft_size)
        object.__setattr__(self, "noise_floor", noise_floor)
        object.__setattr__(self, "onset_min_energy", onset_min)
        object.__setattr__(self, "agc_min_reference", agc_min)
        object.__setattr__(self, "agc_max_reference", agc_max)
        object.__setattr__(self, "agc_decay_s", agc_decay)
        object.__setattr__(self, "baseline_window_s", baseline_win)
        object.__setattr__(self, "default_hop_size", hop)
        object.__setattr__(self, "sidelobe_rejection", sidelobe)
        object.__setattr__(self, "sidelobe_guard_bins", guard_bins)
        object.__setattr__(self, "max_sample_amplitude", max_amp)


@dataclass
class _BandRuntimeState:
    config: BandConfig
    start_bin: int
    end_bin: int
    baseline: float = 0.0
    agc_peak: float = 0.08
    prev_level: float = 0.0
    last_onset_ts: float = -math.inf


def _validate_band_sequence(bands: Sequence[BandConfig]) -> tuple[BandConfig, ...]:
    if isinstance(bands, (str, bytes, bytearray)) or not isinstance(bands, Sequence):
        raise TypeError("bands must be a sequence of BandConfig")
    coerced = tuple(bands)
    seen: set[str] = set()
    for band in coerced:
        if not isinstance(band, BandConfig):
            raise TypeError(f"bands items must be BandConfig, got {type(band).__name__}")
        if band.id in seen:
            raise ValueError(f"Duplicate BandConfig.id {band.id!r}")
        seen.add(band.id)
    return coerced


class MultiBandAnalyzer:
    """Thread-safe configurable multi-band FFT energy & transient onset analyzer.

    Transforms mono PCM sample windows into validated ``AudioFrame`` snapshots
    containing per-band Parseval-calibrated ``raw_energy``, adaptive-AGC ``level``,
    rolling ``baseline``, positive spectral ``flux``, and cooldown-gated 1-frame
    ``onset`` / ``onset_strength`` triggers.
    """

    def __init__(
        self,
        bands: Sequence[BandConfig] | None = None,
        *,
        config: AnalyzerConfig | None = None,
        sample_rate: int | None = None,
        fft_size: int | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if config is not None and (sample_rate is not None or fft_size is not None):
            raise ValueError("Specify either config or sample_rate/fft_size overrides, not both")

        if config is None:
            config = AnalyzerConfig(
                sample_rate=DEFAULT_SAMPLE_RATE if sample_rate is None else sample_rate,
                fft_size=DEFAULT_FFT_SIZE if fft_size is None else fft_size,
            )

        self._config: AnalyzerConfig = config
        self._fft: RealFFT = RealFFT(config.fft_size, window=config.window)
        self._clock: Callable[[], float] = time.monotonic if clock is None else clock
        self._lock = threading.RLock()

        # Parseval energy normalization divisor: N * sum(w[n]^2)
        self._parseval_denom: float = float(self._fft.size) * self._fft.window_power_sum
        self._nyquist_bin: int = self._fft.num_bins - 1
        self._default_dt: float = config.default_hop_size / float(config.sample_rate)

        self._band_states: list[_BandRuntimeState] = []
        self._prev_mags: list[float] | None = None
        self._prev_timestamp: float | None = None
        self._sequence: int = 0

        initial_bands = default_band_configs() if bands is None else bands
        self.update_bands(initial_bands)

    @property
    def config(self) -> AnalyzerConfig:
        return self._config

    @property
    def fft(self) -> RealFFT:
        return self._fft

    @property
    def sample_rate(self) -> int:
        return self._config.sample_rate

    @property
    def fft_size(self) -> int:
        return self._config.fft_size

    @property
    def bands(self) -> tuple[BandConfig, ...]:
        with self._lock:
            return tuple(state.config for state in self._band_states)

    @property
    def band_ids(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(state.config.id for state in self._band_states)

    def update_bands(self, bands: Sequence[BandConfig]) -> None:
        """Atomically update active frequency bands at runtime.

        Preserves rolling baseline/AGC/cooldown state for bands whose ``id`` and
        frequency boundaries (``low_hz``, ``high_hz``) remain unchanged; resets
        state cleanly for newly added or retuned bands.
        """
        validated = _validate_band_sequence(bands)
        with self._lock:
            existing = {state.config.id: state for state in self._band_states}
            next_states: list[_BandRuntimeState] = []
            for band in validated:
                start_bin, end_bin = self._fft.band_bin_range(
                    band.low_hz, band.high_hz, self._config.sample_rate
                )
                prev = existing.get(band.id)
                if (
                    prev is not None
                    and prev.config.low_hz == band.low_hz
                    and prev.config.high_hz == band.high_hz
                ):
                    next_states.append(
                        _BandRuntimeState(
                            config=band,
                            start_bin=start_bin,
                            end_bin=end_bin,
                            baseline=prev.baseline,
                            agc_peak=prev.agc_peak,
                            prev_level=prev.prev_level,
                            last_onset_ts=prev.last_onset_ts,
                        )
                    )
                else:
                    next_states.append(
                        _BandRuntimeState(
                            config=band,
                            start_bin=start_bin,
                            end_bin=end_bin,
                            agc_peak=self._config.agc_min_reference,
                        )
                    )
            self._band_states = next_states

    def reset(self, *, keep_sequence: bool = True) -> None:
        """Clear rolling baselines, AGC envelopes, spectral flux history, and cooldowns."""
        with self._lock:
            for state in self._band_states:
                state.baseline = 0.0
                state.agc_peak = self._config.agc_min_reference
                state.prev_level = 0.0
                state.last_onset_ts = -math.inf
            self._prev_mags = None
            self._prev_timestamp = None
            if not keep_sequence:
                self._sequence = 0

    def next_sequence(self) -> int:
        """Reserve and return the next monotonic frame sequence number."""
        with self._lock:
            seq = self._sequence
            self._sequence += 1
            return seq

    def silent_frame(
        self,
        *,
        timestamp: float | None = None,
        source_connected: bool = True,
    ) -> AudioFrame:
        """Construct a silent ``AudioFrame`` matching current band IDs and sequence."""
        with self._lock:
            ts = self._resolve_timestamp(timestamp)
            seq = self._sequence
            self._sequence += 1
            return AudioFrame.silent(
                timestamp=ts,
                sample_rate=self._config.sample_rate,
                band_ids=tuple(state.config.id for state in self._band_states),
                source_connected=source_connected,
                sequence=seq,
            )

    def _resolve_timestamp(self, timestamp: float | None) -> float:
        if timestamp is None:
            return float(self._clock())
        return _validate_finite_float(timestamp, "timestamp")

    def _prepare_window(self, samples: Sequence[float]) -> tuple[list[float], float, float]:
        """Slice/pad samples to ``fft_size``, sanitize non-finite & extreme values, and compute RMS/peak."""
        n = self._config.fft_size
        limit = self._config.max_sample_amplitude
        count = len(samples)
        if count == 0:
            return ([0.0] * n, 0.0, 0.0)

        if count == n:
            window = samples if isinstance(samples, list) else list(samples)
        elif count > n:
            window = list(samples[count - n :])
        else:
            window = list(samples)
            window.extend([0.0] * (n - count))

        sq_sum = 0.0
        peak = 0.0
        for sample in window:
            a = abs(sample)
            if a > peak:
                peak = a
            sq_sum += sample * sample

        # IEEE-754 guarantee: any NaN/Inf or overflow-inducing sample makes sq_sum non-finite,
        # and any amplitude glitch above max_sample_amplitude trips peak > limit.
        if peak > limit or not math.isfinite(sq_sum) or not math.isfinite(peak):
            neg_limit = -limit
            sanitized = [0.0] * n
            sq_sum = 0.0
            peak = 0.0
            for idx, sample in enumerate(window):
                if isinstance(sample, (int, float)) and not isinstance(sample, bool):
                    val = float(sample)
                    if math.isfinite(val):
                        if val > limit:
                            val = limit
                        elif val < neg_limit:
                            val = neg_limit
                        sanitized[idx] = val
                        a = abs(val)
                        if a > peak:
                            peak = a
                        sq_sum += val * val
            window = sanitized

        rms = math.sqrt(sq_sum / float(n)) if math.isfinite(sq_sum) else 1.0
        if not math.isfinite(rms):
            rms = 1.0
        return (window, rms, peak)

    def analyze(
        self,
        samples: Sequence[float],
        *,
        timestamp: float | None = None,
        source_connected: bool = True,
    ) -> AudioFrame:
        """Analyze one window of mono PCM samples and emit a validated ``AudioFrame``."""
        if not isinstance(source_connected, bool):
            raise TypeError(f"source_connected must be a bool, got {type(source_connected).__name__}")

        with self._lock:
            ts = self._resolve_timestamp(timestamp)
            if self._prev_timestamp is None:
                dt = self._default_dt
            else:
                raw_dt = ts - self._prev_timestamp
                if raw_dt <= 0.0:
                    dt = self._default_dt
                    if raw_dt < 0.0:
                        for state in self._band_states:
                            state.last_onset_ts = -math.inf
                else:
                    dt = min(raw_dt, 0.25)
            self._prev_timestamp = ts

            window, raw_rms, raw_peak = self._prepare_window(samples)
            cfg = self._config
            is_silent = raw_rms <= cfg.noise_floor and raw_peak <= cfg.noise_floor

            mags = [0.0] * self._fft.num_bins if is_silent else self._fft.magnitudes(window)
            prev_mags = self._prev_mags

            baseline_alpha = 1.0 - math.exp(-dt / cfg.baseline_window_s)
            agc_decay_factor = math.exp(-dt / cfg.agc_decay_s)
            inv_parseval = 1.0 / self._parseval_denom
            nyquist_bin = self._nyquist_bin

            band_signals: dict[str, BandSignal] = {}
            for state in self._band_states:
                band = state.config
                start_bin = state.start_bin
                end_bin = state.end_bin

                if is_silent or start_bin > end_bin or band.gain == 0.0:
                    raw_energy = 0.0
                    flux = 0.0
                    neighbor_energy = 0.0
                else:
                    power_sum = 0.0
                    flux_sq_sum = 0.0
                    for k in range(start_bin, end_bin + 1):
                        mag = mags[k]
                        weight = 1.0 if (k == 0 or k == nyquist_bin) else 2.0
                        power_sum += weight * mag * mag
                        if prev_mags is None:
                            diff = mag
                        else:
                            diff = mag - prev_mags[k]
                        if diff > 0.0:
                            flux_sq_sum += weight * diff * diff

                    raw_energy = band.gain * math.sqrt(power_sum * inv_parseval) if math.isfinite(power_sum) else cfg.max_sample_amplitude
                    flux = band.gain * math.sqrt(flux_sq_sum * inv_parseval) if math.isfinite(flux_sq_sum) else cfg.max_sample_amplitude
                    if not math.isfinite(raw_energy):
                        raw_energy = cfg.max_sample_amplitude
                    if not math.isfinite(flux):
                        flux = cfg.max_sample_amplitude

                    # Measure immediate exterior guard bins to reject Hann boundary sidelobes
                    # without desensitizing distant frequency bands (e.g., quiet hi-hats under sub-bass).
                    guard = cfg.sidelobe_guard_bins
                    if guard > 0 and cfg.sidelobe_rejection > 0.0:
                        neighbor_power = 0.0
                        low_guard_start = max(1, start_bin - guard)
                        for k in range(low_guard_start, start_bin):
                            mag = mags[k]
                            neighbor_power += 2.0 * mag * mag
                        high_guard_end = min(nyquist_bin, end_bin + guard)
                        for k in range(end_bin + 1, high_guard_end + 1):
                            mag = mags[k]
                            weight = 1.0 if k == nyquist_bin else 2.0
                            neighbor_power += weight * mag * mag
                        neighbor_energy = (
                            band.gain * math.sqrt(neighbor_power * inv_parseval)
                            if math.isfinite(neighbor_power)
                            else cfg.max_sample_amplitude
                        )
                        if not math.isfinite(neighbor_energy):
                            neighbor_energy = cfg.max_sample_amplitude
                    else:
                        neighbor_energy = 0.0

                # Apply absolute noise floor gate so silence stays cleanly at 0.0
                if raw_energy <= cfg.noise_floor:
                    raw_energy = 0.0
                    flux = 0.0

                # Band-local Hann sidelobe rejection floor for AGC level and onset gating
                sidelobe_floor = neighbor_energy * cfg.sidelobe_rejection
                effective_floor = max(cfg.noise_floor, sidelobe_floor)
                effective_energy = raw_energy if raw_energy > effective_floor else 0.0

                # Adaptive AGC peak envelope (fast attack, slow decay, bounded to [agc_min, agc_max]
                # so transient hot/corrupt glitches cannot wedge AGC into multi-minute blackout)
                decayed_agc = max(cfg.agc_min_reference, state.agc_peak * agc_decay_factor)
                state.agc_peak = min(cfg.agc_max_reference, max(decayed_agc, effective_energy))

                if effective_energy <= 0.0:
                    instant_level = 0.0
                else:
                    denom = max(state.agc_peak - effective_floor, 1e-9)
                    instant_level = min(1.0, max(0.0, (effective_energy - effective_floor) / denom))

                # Asymmetric smoothing: faster attack for punchy visuals, smooth release
                if band.smoothing == 0.0:
                    level = instant_level
                elif instant_level >= state.prev_level:
                    attack_s = band.smoothing * 0.35
                    level = attack_s * state.prev_level + (1.0 - attack_s) * instant_level
                else:
                    level = band.smoothing * state.prev_level + (1.0 - band.smoothing) * instant_level

                if instant_level == 0.0 and level < 1e-4:
                    level = 0.0
                level = min(1.0, max(0.0, level))
                state.prev_level = level

                # Evaluate transient onset against pre-update rolling baseline
                prior_baseline = state.baseline
                effective_onset_min = max(cfg.onset_min_energy, sidelobe_floor)
                effective_baseline = max(prior_baseline, effective_onset_min)
                threshold_energy = effective_baseline * band.onset_threshold
                min_flux_ratio = max(0.15, (band.onset_threshold - 1.0) * 0.4)
                min_flux = max(effective_onset_min * 0.4, effective_baseline * min_flux_ratio)
                cooldown_ready = (ts - state.last_onset_ts) * 1000.0 >= band.cooldown_ms

                onset = (
                    effective_energy >= effective_onset_min
                    and effective_energy >= threshold_energy
                    and flux >= min_flux
                    and cooldown_ready
                )
                if onset:
                    over = max(0.0, (effective_energy / max(threshold_energy, 1e-9)) - 1.0)
                    flux_norm = min(1.0, flux / max(state.agc_peak, cfg.agc_min_reference))
                    onset_strength = min(1.0, max(0.1, 0.4 * min(1.0, over) + 0.6 * flux_norm))
                    state.last_onset_ts = ts
                else:
                    onset_strength = 0.0

                # Update rolling baseline after onset evaluation (capped at agc_max_reference
                # so single glitch hops cannot poison onset threshold for multiple seconds)
                bounded_energy = min(effective_energy, cfg.agc_max_reference)
                new_baseline = (1.0 - baseline_alpha) * prior_baseline + baseline_alpha * bounded_energy
                if effective_energy == 0.0 and new_baseline < 1e-6:
                    new_baseline = 0.0
                state.baseline = new_baseline

                band_signals[band.id] = BandSignal(
                    band_id=band.id,
                    level=level,
                    raw_energy=raw_energy,
                    baseline=prior_baseline,
                    flux=flux,
                    onset=onset,
                    onset_strength=onset_strength,
                )

            self._prev_mags = mags
            seq = self._sequence
            self._sequence += 1

            return AudioFrame(
                timestamp=ts,
                sample_rate=cfg.sample_rate,
                rms=min(1.0, max(0.0, raw_rms)),
                peak=min(1.0, max(0.0, raw_peak)),
                bands=band_signals,
                is_silent=is_silent,
                source_connected=source_connected,
                sequence=seq,
            )


__all__ = [
    "AnalyzerConfig",
    "DEFAULT_AGC_MAX_REFERENCE",
    "DEFAULT_FFT_SIZE",
    "DEFAULT_MAX_SAMPLE_AMPLITUDE",
    "DEFAULT_SAMPLE_RATE",
    "MultiBandAnalyzer",
    "RealFFT",
    "SampleRingBuffer",
]
