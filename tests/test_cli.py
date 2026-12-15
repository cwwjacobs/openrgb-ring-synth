"""CLI argument parsing, security guard, and runtime assembly tests (KSL-04)."""

from __future__ import annotations

from http.client import HTTPConnection
import json
from pathlib import Path
import shutil

import pytest

from openrgb_ring_synth.cli import create_runtime, parse_args

REPO_PRESETS_DIR = Path(__file__).resolve().parents[1] / "presets"


def _copy_starter_presets(dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    for src in REPO_PRESETS_DIR.glob("*.json"):
        shutil.copy2(src, dest / src.name)
    return dest


def test_cli_defaults_and_custom_flags(tmp_path: Path) -> None:
    defaults = parse_args([])
    assert defaults.host == "127.0.0.1"
    assert defaults.port == 8765
    assert defaults.openrgb_host == "127.0.0.1"
    assert defaults.openrgb_port == 6742
    assert defaults.audio_device == "@DEFAULT_MONITOR@"
    assert defaults.no_audio is False
    assert defaults.no_sdk is False
    assert defaults.sdk_max_fps == pytest.approx(30.0)

    custom = parse_args(
        [
            "--host",
            "localhost",
            "--port",
            "0",
            "--openrgb-port",
            "6743",
            "--preset",
            "ring-split-halo",
            "--presets-dir",
            str(tmp_path / "presets"),
            "--topology",
            str(tmp_path / "topo.json"),
            "--audio-device",
            "alsa_output.pci.analog-stereo.monitor",
            "--telemetry-hz",
            "25",
            "--no-audio",
            "--no-sdk",
            "--sdk-max-fps",
            "24",
        ]
    )
    assert custom.host == "localhost"
    assert custom.port == 0
    assert custom.openrgb_port == 6743
    assert custom.preset == "ring-split-halo"
    assert custom.audio_device == "alsa_output.pci.analog-stereo.monitor"
    assert custom.telemetry_hz == pytest.approx(25.0)
    assert custom.no_audio is True
    assert custom.no_sdk is True
    assert custom.sdk_max_fps == pytest.approx(24.0)


@pytest.mark.parametrize(
    "bad_argv",
    [
        ["--host", "0.0.0.0"],
        ["--host", "192.168.1.50"],
        ["--host", "::"],
        ["--openrgb-host", "0.0.0.0"],
        ["--port", "70000"],
        ["--port", "-1"],
        ["--openrgb-port", "0"],
        ["--audio-device", "@DEFAULT_SOURCE@"],
        ["--audio-device", "alsa_input.usb-mic"],
        ["--audio-device", "bluez_input.00_11_22_33"],
        ["--telemetry-hz", "120"],
        ["--telemetry-hz", "0"],
        ["--sdk-max-fps", "0"],
        ["--sdk-max-fps", "500"],
        ["--sdk-max-fps", "nan"],
    ],
)
def test_cli_rejects_unsafe_hosts_ports_and_mic_sources(bad_argv: list[str]) -> None:
    """Enforce localhost-only binding and read-only sink-monitor invariant at CLI boundary."""
    with pytest.raises(SystemExit) as exc_info:
        parse_args(bad_argv)
    assert exc_info.value.code == 2


def test_cli_create_runtime_boots_and_serves_state(tmp_path: Path) -> None:
    presets_dir = _copy_starter_presets(tmp_path / "presets")
    args = parse_args(
        [
            "--host",
            "127.0.0.1",
            "--port",
            "0",
            "--presets-dir",
            str(presets_dir),
            "--topology",
            str(tmp_path / "topology.json"),
            "--preset",
            "dual-counter-comet",
            "--no-audio",
            "--no-sdk",
        ]
    )
    engine, server = create_runtime(args)
    with engine, server:
        conn = HTTPConnection("127.0.0.1", server.port, timeout=2.0)
        try:
            conn.request("GET", "/api/v1/state")
            resp = conn.getresponse()
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["preset"]["id"] == "dual-counter-comet"
            assert data["audio"]["enabled"] is False
            assert data["sdk"]["enabled"] is False
        finally:
            conn.close()
