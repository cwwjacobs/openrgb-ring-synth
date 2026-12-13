"""Command-line launcher for openrgb-ring-synth engine and localhost Web UI."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path
import signal
import sys
import threading

from openrgb_ring_synth.audio.capture import (
    DEFAULT_MONITOR_DEVICE,
    CaptureConfig,
    validate_monitor_device,
)
from openrgb_ring_synth.engine import (
    DEFAULT_PRESETS_DIR,
    DEFAULT_TOPOLOGY_PATH,
    RingSynthEngine,
)
from openrgb_ring_synth.sdk.protocol import DEFAULT_HOST, DEFAULT_PORT
from openrgb_ring_synth.web.server import (
    DEFAULT_WEB_HOST,
    DEFAULT_WEB_PORT,
    LocalWebServer,
    validate_localhost_host,
)


def _localhost_type(value: str) -> str:
    try:
        return validate_localhost_host(value)
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _monitor_device_type(value: str) -> str:
    try:
        return validate_monitor_device(value)
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _port_type(min_port: int) -> object:
    def parse(value: str) -> int:
        try:
            port = int(value)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(f"Invalid port {value!r}; expected integer") from exc
        if not (min_port <= port <= 65535):
            raise argparse.ArgumentTypeError(
                f"Port must be between {min_port} and 65535, got {port}"
            )
        return port

    return parse


def _telemetry_hz_type(value: str) -> float:
    try:
        hz = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Invalid telemetry Hz {value!r}") from exc
    if not (1.0 <= hz <= 60.0):
        raise argparse.ArgumentTypeError(f"telemetry-hz must be between 1.0 and 60.0, got {hz}")
    return hz


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser with localhost-only and sink-monitor guards."""
    parser = argparse.ArgumentParser(
        prog="openrgb-ring-synth",
        description=(
            "Modular, ring-aware, audio-reactive RGB engine and localhost Web UI "
            "for OpenRGB SDK Server via read-only PipeWire sink monitor capture."
        ),
    )
    parser.add_argument(
        "--host",
        type=_localhost_type,
        default=DEFAULT_WEB_HOST,
        help=f"Localhost bind address for the Web UI/API (default: {DEFAULT_WEB_HOST}; non-localhost rejected).",
    )
    parser.add_argument(
        "--port",
        type=_port_type(0),
        default=DEFAULT_WEB_PORT,
        help=f"HTTP/WebSocket port (default: {DEFAULT_WEB_PORT}; 0 picks an ephemeral port).",
    )
    parser.add_argument(
        "--openrgb-host",
        type=_localhost_type,
        default=DEFAULT_HOST,
        help=f"OpenRGB SDK Server localhost address (default: {DEFAULT_HOST}).",
    )
    parser.add_argument(
        "--openrgb-port",
        type=_port_type(1),
        default=DEFAULT_PORT,
        help=f"OpenRGB SDK Server TCP port (default: {DEFAULT_PORT}).",
    )
    parser.add_argument(
        "--preset",
        default=None,
        help="Optional preset ID to activate at startup (default: ice-comet-bass-flash or first available).",
    )
    parser.add_argument(
        "--presets-dir",
        type=Path,
        default=DEFAULT_PRESETS_DIR,
        help=f"Directory for JSON presets (default: {DEFAULT_PRESETS_DIR}).",
    )
    parser.add_argument(
        "--topology",
        type=Path,
        default=DEFAULT_TOPOLOGY_PATH,
        help=f"Path to fan ring topology JSON file (default: {DEFAULT_TOPOLOGY_PATH}).",
    )
    parser.add_argument(
        "--audio-device",
        type=_monitor_device_type,
        default=DEFAULT_MONITOR_DEVICE,
        help=(
            f"Read-only PipeWire output sink monitor source (default: {DEFAULT_MONITOR_DEVICE}; "
            "microphone sources are strictly forbidden)."
        ),
    )
    parser.add_argument(
        "--telemetry-hz",
        type=_telemetry_hz_type,
        default=30.0,
        help="WebSocket telemetry broadcast rate in Hz (1..60, default: 30.0).",
    )
    parser.add_argument(
        "--no-audio",
        action="store_true",
        help="Disable PipeWire monitor capture (runs in silent/simulation audio mode).",
    )
    parser.add_argument(
        "--no-sdk",
        action="store_true",
        help="Disable OpenRGB SDK TCP transport (runs in local UI preview mode only).",
    )
    return parser


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    return build_parser().parse_args(argv)


def create_runtime(args: argparse.Namespace) -> tuple[RingSynthEngine, LocalWebServer]:
    """Construct the configured `(RingSynthEngine, LocalWebServer)` pair without starting threads."""
    validate_localhost_host(args.host)
    validate_localhost_host(args.openrgb_host)
    validate_monitor_device(args.audio_device)

    audio_config = CaptureConfig(device=args.audio_device)
    engine = RingSynthEngine(
        topology_path=args.topology,
        presets_dir=args.presets_dir,
        initial_preset=args.preset,
        enable_audio=not args.no_audio,
        audio_config=audio_config,
        enable_sdk=not args.no_sdk,
        openrgb_host=args.openrgb_host,
        openrgb_port=args.openrgb_port,
    )
    server = LocalWebServer(
        engine,
        host=args.host,
        port=args.port,
        telemetry_hz=args.telemetry_hz,
    )
    return engine, server


def main(argv: Sequence[str] | None = None) -> int:
    """Entrypoint for `openrgb-ring-synth` CLI with clean SIGINT/SIGTERM lifecycle."""
    args = parse_args(argv)
    try:
        engine, server = create_runtime(args)
    except Exception as exc:
        print(f"openrgb-ring-synth: startup error: {exc}", file=sys.stderr)
        return 2

    stop_event = threading.Event()

    def _handle_signal(signum: int, _frame: object) -> None:
        stop_event.set()

    prev_sigint = signal.getsignal(signal.SIGINT)
    prev_sigterm = signal.getsignal(signal.SIGTERM)
    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGINT, _handle_signal)
        signal.signal(signal.SIGTERM, _handle_signal)

    try:
        engine.start()
        server.start()
        print(
            f"openrgb-ring-synth listening on {server.url} "
            f"(ws: {server.ws_url}, preset: {engine.preset.id}, "
            f"audio: {'off' if args.no_audio else args.audio_device}, "
            f"sdk: {'off' if args.no_sdk else f'{args.openrgb_host}:{args.openrgb_port}'})",
            flush=True,
        )
        while not stop_event.is_set():
            stop_event.wait(timeout=0.2)
        return 0
    except KeyboardInterrupt:
        return 0
    finally:
        server.stop()
        engine.stop()
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGINT, prev_sigint)
            signal.signal(signal.SIGTERM, prev_sigterm)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
