"""Versioned JSON REST API router (`/api/v1/*`) decoupled from HTTP transport."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
import json
from typing import Any
from urllib.parse import unquote

from openrgb_ring_synth.compositor.presets import check_preset_topology
from openrgb_ring_synth.engine import EngineConflictError, RingSynthEngine
from openrgb_ring_synth.models import BLACK, WHITE

MAX_API_BODY_BYTES = 1024 * 1024


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Non-standard JSON constant {token!r} is not allowed (RFC 8259)")


@dataclass(frozen=True)
class ApiResponse:
    """Structured HTTP JSON response emitted by `ApiRouter`."""

    status: int
    body: dict[str, Any]
    headers: dict[str, str] = field(default_factory=dict)

    def to_json_bytes(self) -> bytes:
        return json.dumps(self.body, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _ok(body: dict[str, Any], status: int = 200) -> ApiResponse:
    return ApiResponse(status=status, body=body)


def _err(status: int, code: str, message: str, *, headers: dict[str, str] | None = None) -> ApiResponse:
    return ApiResponse(
        status=status,
        body={"error": message, "code": code},
        headers=dict(headers) if headers else {},
    )


def _parse_json_body(
    raw_body: bytes,
    *,
    allow_empty: bool = False,
) -> Any:
    if len(raw_body) > MAX_API_BODY_BYTES:
        raise ValueError(f"Request body exceeds maximum size of {MAX_API_BODY_BYTES} bytes")
    if not raw_body or not raw_body.strip():
        if allow_empty:
            return None
        raise ValueError("Request body must contain valid JSON")
    try:
        text = raw_body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Request body must be valid UTF-8 JSON") from exc
    try:
        return json.loads(text, parse_constant=_reject_json_constant)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Malformed JSON body: {exc.msg}") from exc


def _require_json_object(payload: Any, label: str = "Request body") -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError(f"{label} must be a JSON object")
    return payload


def _decode_segment(raw: str) -> str:
    decoded = unquote(raw)
    if not decoded or "/" in decoded or "\\" in decoded or "\x00" in decoded:
        raise ValueError(f"Invalid path identifier {raw!r}")
    return decoded


class ApiRouter:
    """Routes `/api/v1/*` requests to `RingSynthEngine` with strict validation & HTTP semantics."""

    def __init__(self, engine: RingSynthEngine) -> None:
        self._engine = engine

    def dispatch(self, method: str, path: str, raw_body: bytes = b"") -> ApiResponse:
        verb = method.upper()
        cleaned = path.rstrip("/") or "/"
        parts = [seg for seg in cleaned.split("/") if seg]

        if len(parts) < 3 or parts[0] != "api" or parts[1] != "v1":
            return _err(404, "not_found", f"Unknown API route: {path}")

        resource = parts[2]
        tail = parts[3:]

        try:
            if resource == "state" and not tail:
                return self._handle_state(verb)
            if resource == "telemetry" and not tail:
                return self._handle_telemetry(verb)
            if resource == "engine" and not tail:
                return self._handle_engine(verb, raw_body)
            if resource == "presets":
                return self._handle_presets(verb, tail, raw_body)
            if resource == "layers":
                return self._handle_layers(verb, tail, raw_body)
            if resource == "bands":
                return self._handle_bands(verb, tail, raw_body)
            if resource == "audio":
                return self._handle_audio(verb, tail, raw_body)
            if resource == "topology":
                return self._handle_topology(verb, tail, raw_body)
            if resource == "mapper":
                return self._handle_mapper(verb, tail, raw_body)
            return _err(404, "not_found", f"Unknown API endpoint: {path}")
        except EngineConflictError as exc:
            return _err(409, "conflict", str(exc))
        except FileExistsError as exc:
            return _err(409, "conflict", str(exc))
        except KeyError as exc:
            message = exc.args[0] if exc.args else str(exc)
            return _err(404, "not_found", str(message))
        except FileNotFoundError as exc:
            return _err(404, "not_found", str(exc))
        except (ValueError, TypeError, IndexError) as exc:
            return _err(400, "bad_request", str(exc))

    # ------------------------------------------------------------------
    # State / Telemetry / Engine
    # ------------------------------------------------------------------

    def _handle_state(self, verb: str) -> ApiResponse:
        if verb != "GET":
            return _err(405, "method_not_allowed", f"Method {verb} not allowed", headers={"Allow": "GET"})
        return _ok(self._engine.get_state())

    def _handle_telemetry(self, verb: str) -> ApiResponse:
        if verb != "GET":
            return _err(405, "method_not_allowed", f"Method {verb} not allowed", headers={"Allow": "GET"})
        return _ok(self._engine.get_telemetry())

    def _handle_engine(self, verb: str, raw_body: bytes) -> ApiResponse:
        if verb != "PATCH":
            return _err(405, "method_not_allowed", f"Method {verb} not allowed", headers={"Allow": "PATCH"})
        payload = _require_json_object(_parse_json_body(raw_body))
        state = self._engine.apply_engine_patch(payload)
        return _ok({"state": state})

    # ------------------------------------------------------------------
    # Presets
    # ------------------------------------------------------------------

    def _handle_presets(self, verb: str, tail: list[str], raw_body: bytes) -> ApiResponse:
        if not tail:
            if verb != "GET":
                return _err(405, "method_not_allowed", f"Method {verb} not allowed", headers={"Allow": "GET"})
            return _ok(
                {
                    "presets": self._engine.list_presets(),
                    "active_preset_id": self._engine.preset.id,
                }
            )

        if len(tail) == 1 and tail[0] == "import":
            if verb != "POST":
                return _err(405, "method_not_allowed", f"Method {verb} not allowed", headers={"Allow": "POST"})
            payload = _require_json_object(_parse_json_body(raw_body))
            if "preset" in payload and isinstance(payload["preset"], Mapping):
                preset_data = payload["preset"]
                overwrite = payload.get("overwrite", True)
                activate = payload.get("activate", False)
            else:
                preset_data = payload
                overwrite = True
                activate = False
            imported = self._engine.import_preset(preset_data, overwrite=overwrite, activate=activate)
            return _ok(
                {
                    "preset": imported.to_dict(),
                    "presets": self._engine.list_presets(),
                },
                status=201,
            )

        preset_id = _decode_segment(tail[0])

        if len(tail) == 1:
            if verb == "GET":
                preset = self._engine.get_stored_preset(preset_id)
                return _ok({"preset": preset.to_dict()})
            if verb == "PUT":
                raw = _parse_json_body(raw_body, allow_empty=True)
                if raw is not None:
                    raw = _require_json_object(raw)
                saved = self._engine.save_preset(raw, preset_id=preset_id, activate=True)
                return _ok(
                    {
                        "preset": saved.to_dict(),
                        "presets": self._engine.list_presets(),
                    }
                )
            if verb == "DELETE":
                self._engine.delete_preset(preset_id)
                return _ok(
                    {
                        "deleted": True,
                        "id": preset_id,
                        "presets": self._engine.list_presets(),
                    }
                )
            return _err(
                405,
                "method_not_allowed",
                f"Method {verb} not allowed",
                headers={"Allow": "GET, PUT, DELETE"},
            )

        if len(tail) == 2:
            action = tail[1]
            if action == "activate":
                if verb != "POST":
                    return _err(405, "method_not_allowed", f"Method {verb} not allowed", headers={"Allow": "POST"})
                activated = self._engine.activate_preset(preset_id)
                return _ok(
                    {
                        "preset": activated.to_dict(),
                        "state": self._engine.get_state(),
                    }
                )
            if action == "duplicate":
                if verb != "POST":
                    return _err(405, "method_not_allowed", f"Method {verb} not allowed", headers={"Allow": "POST"})
                payload = _require_json_object(_parse_json_body(raw_body))
                new_id = payload.get("new_id")
                if not isinstance(new_id, str) or not new_id.strip():
                    raise ValueError("duplicate requires a non-empty string 'new_id'")
                new_name = payload.get("new_name")
                if new_name is not None and not isinstance(new_name, str):
                    raise ValueError("'new_name' must be a string or null")
                overwrite = payload.get("overwrite", False)
                activate = payload.get("activate", False)
                cloned = self._engine.duplicate_preset(
                    preset_id,
                    new_id,
                    new_name=new_name,
                    overwrite=overwrite,
                    activate=activate,
                )
                return _ok(
                    {
                        "preset": cloned.to_dict(),
                        "presets": self._engine.list_presets(),
                    },
                    status=201,
                )

        return _err(404, "not_found", f"Unknown presets route: /api/v1/presets/{'/'.join(tail)}")

    # ------------------------------------------------------------------
    # Layers
    # ------------------------------------------------------------------

    def _handle_layers(self, verb: str, tail: list[str], raw_body: bytes) -> ApiResponse:
        if not tail:
            if verb != "POST":
                return _err(405, "method_not_allowed", f"Method {verb} not allowed", headers={"Allow": "POST"})
            payload = _require_json_object(_parse_json_body(raw_body))
            index = payload.pop("index", None) if "index" in payload else None
            if "layer" in payload:
                unknown_wrapper = sorted(set(payload.keys()) - {"layer"})
                if unknown_wrapper:
                    raise ValueError(
                        f"Unknown wrapper field(s) in layer request: {', '.join(unknown_wrapper)}"
                    )
                layer_payload = payload["layer"]
            else:
                layer_payload = payload
            if not isinstance(layer_payload, Mapping):
                raise ValueError("Layer specification must be a JSON object")
            added = self._engine.add_layer(layer_payload, index=index)
            return _ok(
                {
                    "layer": added.to_dict(),
                    "preset": self._engine.preset.to_dict(),
                },
                status=201,
            )

        if len(tail) == 1 and tail[0] == "reorder":
            if verb != "POST":
                return _err(405, "method_not_allowed", f"Method {verb} not allowed", headers={"Allow": "POST"})
            payload = _require_json_object(_parse_json_body(raw_body))
            if "layer_ids" not in payload:
                raise ValueError("reorder requires 'layer_ids' array")
            updated = self._engine.reorder_layers(payload["layer_ids"])
            return _ok({"preset": updated.to_dict()})

        if len(tail) == 1:
            layer_id = _decode_segment(tail[0])
            if verb == "PATCH":
                payload = _require_json_object(_parse_json_body(raw_body))
                updated_layer = self._engine.update_layer(layer_id, payload)
                return _ok(
                    {
                        "layer": updated_layer.to_dict(),
                        "preset": self._engine.preset.to_dict(),
                    }
                )
            if verb == "DELETE":
                updated_preset = self._engine.remove_layer(layer_id)
                return _ok(
                    {
                        "deleted": True,
                        "id": layer_id,
                        "preset": updated_preset.to_dict(),
                    }
                )
            return _err(
                405,
                "method_not_allowed",
                f"Method {verb} not allowed",
                headers={"Allow": "PATCH, DELETE"},
            )

        return _err(404, "not_found", f"Unknown layers route: /api/v1/layers/{'/'.join(tail)}")

    # ------------------------------------------------------------------
    # Bands
    # ------------------------------------------------------------------

    def _handle_bands(self, verb: str, tail: list[str], raw_body: bytes) -> ApiResponse:
        if not tail:
            if verb != "PUT":
                return _err(405, "method_not_allowed", f"Method {verb} not allowed", headers={"Allow": "PUT"})
            payload = _parse_json_body(raw_body)
            if isinstance(payload, dict):
                if "bands" not in payload:
                    raise ValueError("PUT /api/v1/bands requires a 'bands' list")
                bands_list = payload["bands"]
            elif isinstance(payload, list):
                bands_list = payload
            else:
                raise ValueError("PUT /api/v1/bands expects a JSON object with 'bands' or a JSON array")
            updated = self._engine.update_bands(bands_list)
            return _ok(
                {
                    "bands": [b.to_dict() for b in updated.bands],
                    "preset": updated.to_dict(),
                }
            )

        if len(tail) == 1:
            band_id = _decode_segment(tail[0])
            if verb != "PATCH":
                return _err(405, "method_not_allowed", f"Method {verb} not allowed", headers={"Allow": "PATCH"})
            payload = _require_json_object(_parse_json_body(raw_body))
            band = self._engine.patch_band(band_id, payload)
            return _ok(
                {
                    "band": band.to_dict(),
                    "preset": self._engine.preset.to_dict(),
                }
            )

        return _err(404, "not_found", f"Unknown bands route: /api/v1/bands/{'/'.join(tail)}")

    # ------------------------------------------------------------------
    # Audio Sink Monitor Sources & Device Selection
    # ------------------------------------------------------------------

    def _handle_audio(self, verb: str, tail: list[str], raw_body: bytes) -> ApiResponse:
        if not tail:
            if verb != "PATCH":
                return _err(405, "method_not_allowed", f"Method {verb} not allowed", headers={"Allow": "PATCH"})
            payload = _require_json_object(_parse_json_body(raw_body))
            unknown = sorted(set(payload.keys()) - {"device"})
            if unknown:
                raise ValueError(f"Unknown audio patch field(s): {', '.join(unknown)}")
            if "device" not in payload:
                raise ValueError("PATCH /api/v1/audio requires 'device'")
            audio_status = self._engine.set_audio_device(payload["device"])
            return _ok({"audio": audio_status, "state": self._engine.get_state()})

        if len(tail) == 1 and tail[0] == "sources":
            if verb != "GET":
                return _err(405, "method_not_allowed", f"Method {verb} not allowed", headers={"Allow": "GET"})
            sources = self._engine.list_audio_sources()
            audio_status = self._engine.get_telemetry()["audio"]
            return _ok(
                {
                    "sources": sources,
                    "current_device": audio_status.get("device"),
                    "audio": audio_status,
                }
            )

        return _err(404, "not_found", f"Unknown audio route: /api/v1/audio/{'/'.join(tail)}")

    # ------------------------------------------------------------------
    # Topology & Interactive LED Mapper
    # ------------------------------------------------------------------

    def _handle_topology(self, verb: str, tail: list[str], raw_body: bytes) -> ApiResponse:
        if len(tail) == 1 and tail[0] == "halo2":
            if verb != "POST":
                return _err(405, "method_not_allowed", f"Method {verb} not allowed", headers={"Allow": "POST"})
            payload = _require_json_object(_parse_json_body(raw_body))
            unknown = sorted(
                set(payload.keys()) - {"fan_count", "controller_name", "zone_index", "total_leds", "persist"}
            )
            if unknown:
                raise ValueError(f"Unknown halo2 layout field(s): {', '.join(unknown)}")
            if "fan_count" not in payload:
                raise ValueError("POST /api/v1/topology/halo2 requires 'fan_count'")
            saved = self._engine.apply_halo2_layout(
                payload["fan_count"],
                controller_name=payload.get("controller_name"),
                zone_index=payload.get("zone_index"),
                total_leds=payload.get("total_leds"),
                persist=payload.get("persist", True),
            )
            warnings = list(check_preset_topology(self._engine.preset, saved))
            return _ok({"topology": saved.to_dict(), "warnings": warnings})

        if tail:
            return _err(404, "not_found", f"Unknown topology route: /api/v1/topology/{'/'.join(tail)}")

        if verb == "GET":
            topo = self._engine.topology
            warnings = list(check_preset_topology(self._engine.preset, topo))
            return _ok({"topology": topo.to_dict(), "warnings": warnings})
        if verb == "PUT":
            payload = _require_json_object(_parse_json_body(raw_body))
            if "topology" in payload and isinstance(payload["topology"], Mapping):
                topo_data = payload["topology"]
                persist = payload.get("persist", True)
            else:
                topo_data = payload
                persist = True
            saved = self._engine.set_topology(topo_data, persist=persist)
            warnings = list(check_preset_topology(self._engine.preset, saved))
            return _ok({"topology": saved.to_dict(), "warnings": warnings})
        return _err(
            405,
            "method_not_allowed",
            f"Method {verb} not allowed",
            headers={"Allow": "GET, PUT"},
        )

    def _handle_mapper(self, verb: str, tail: list[str], raw_body: bytes) -> ApiResponse:
        if len(tail) == 1 and tail[0] == "probe":
            if verb != "POST":
                return _err(405, "method_not_allowed", f"Method {verb} not allowed", headers={"Allow": "POST"})
            payload = _require_json_object(_parse_json_body(raw_body))
            mode = payload.get("mode")
            if mode is None:
                if "led_index" in payload or "led_idx" in payload:
                    mode = "single"
                elif "start_index" in payload or "start_idx" in payload:
                    mode = "range"
                elif "indices" in payload:
                    mode = "indices"
                elif "ring_id" in payload:
                    mode = "ring"
                else:
                    raise ValueError("mapper/probe requires 'mode' (single, range, indices, ring, blocks, clear)")

            led_index = payload.get("led_index", payload.get("led_idx"))
            start_index = payload.get("start_index", payload.get("start_idx"))
            end_index = payload.get("end_index", payload.get("end_idx"))
            indices = payload.get("indices")
            ring_id = payload.get("ring_id")
            color = payload.get("color", WHITE)
            background = payload.get("background", BLACK)
            block_size = payload.get("block_size")
            block_colors = payload.get("block_colors")

            probe_result = self._engine.probe_mapper(
                mode=mode,
                led_index=led_index,
                start_index=start_index,
                end_index=end_index,
                indices=indices,
                ring_id=ring_id,
                color=color,
                background=background,
                block_size=block_size,
                block_colors=block_colors,
            )
            return _ok({"mapper": probe_result})

        if len(tail) == 1 and tail[0] == "exit":
            if verb != "POST":
                return _err(405, "method_not_allowed", f"Method {verb} not allowed", headers={"Allow": "POST"})
            self._engine.exit_mapper()
            return _ok({"mode": self._engine.mode.value, "state": self._engine.get_state()})

        return _err(404, "not_found", f"Unknown mapper route: /api/v1/mapper/{'/'.join(tail)}")
