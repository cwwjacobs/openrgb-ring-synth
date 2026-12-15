/**
 * Typed REST API client and auto-reconnecting RFC 6455 WebSocket telemetry client.
 */

export class ApiError extends Error {
  constructor(message, status, code) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code || "error";
  }
}

export async function requestJson(url, options = {}) {
  const headers = { ...(options.headers || {}) };
  let body = options.body;
  if (body !== undefined && typeof body !== "string") {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(body);
  }
  const response = await fetch(url, {
    method: options.method || "GET",
    headers,
    body,
    cache: "no-store",
  });
  let parsed = null;
  try {
    parsed = await response.json();
  } catch {
    parsed = null;
  }
  if (!response.ok) {
    const message = (parsed && parsed.error) || `HTTP ${response.status}`;
    const code = (parsed && parsed.code) || "http_error";
    throw new ApiError(message, response.status, code);
  }
  return parsed;
}

export const api = {
  getState: () => requestJson("/api/v1/state"),

  // Engine globals
  patchEngine: (patch) =>
    requestJson("/api/v1/engine", { method: "PATCH", body: patch }),

  // Presets
  listPresets: () => requestJson("/api/v1/presets"),
  getPreset: (id) => requestJson(`/api/v1/presets/${encodeURIComponent(id)}`),
  activatePreset: (id) =>
    requestJson(`/api/v1/presets/${encodeURIComponent(id)}/activate`, { method: "POST" }),
  savePreset: (id, body = undefined) =>
    requestJson(`/api/v1/presets/${encodeURIComponent(id)}`, { method: "PUT", body }),
  duplicatePreset: (id, payload) =>
    requestJson(`/api/v1/presets/${encodeURIComponent(id)}/duplicate`, {
      method: "POST",
      body: payload,
    }),
  deletePreset: (id) =>
    requestJson(`/api/v1/presets/${encodeURIComponent(id)}`, { method: "DELETE" }),
  importPreset: (preset, { overwrite = true, activate = true } = {}) =>
    requestJson("/api/v1/presets/import", {
      method: "POST",
      body: { preset, overwrite, activate },
    }),

  // Layers
  addLayer: (layer, index = undefined) => {
    const payload = index === undefined ? { layer } : { layer, index };
    return requestJson("/api/v1/layers", { method: "POST", body: payload });
  },
  patchLayer: (id, patch) =>
    requestJson(`/api/v1/layers/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: patch,
    }),
  deleteLayer: (id) =>
    requestJson(`/api/v1/layers/${encodeURIComponent(id)}`, { method: "DELETE" }),
  reorderLayers: (layerIds) =>
    requestJson("/api/v1/layers/reorder", {
      method: "POST",
      body: { layer_ids: layerIds },
    }),

  // Bands
  replaceBands: (bands) =>
    requestJson("/api/v1/bands", { method: "PUT", body: { bands } }),
  patchBand: (id, patch) =>
    requestJson(`/api/v1/bands/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: patch,
    }),

  // Topology & Mapper
  getTopology: () => requestJson("/api/v1/topology"),
  saveTopology: (topology, persist = true) =>
    requestJson("/api/v1/topology", {
      method: "PUT",
      body: { topology, persist },
    }),
  probeMapper: (payload) =>
    requestJson("/api/v1/mapper/probe", { method: "POST", body: payload }),
  exitMapper: () =>
    requestJson("/api/v1/mapper/exit", { method: "POST" }),
};

export class TelemetrySocket {
  constructor({ onTelemetry, onStatus }) {
    this._onTelemetry = onTelemetry;
    this._onStatus = onStatus;
    this._ws = null;
    this._stopped = false;
    this._reconnectDelayMs = 400;
    this._timer = null;
  }

  start() {
    this._stopped = false;
    this._connect();
  }

  stop() {
    this._stopped = true;
    if (this._timer !== null) {
      clearTimeout(this._timer);
      this._timer = null;
    }
    if (this._ws) {
      try {
        this._ws.close();
      } catch {
        // ignore
      }
      this._ws = null;
    }
  }

  _connect() {
    if (this._stopped) return;
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const url = `${proto}//${window.location.host}/ws`;
    const ws = new WebSocket(url);
    this._ws = ws;

    ws.addEventListener("open", () => {
      this._reconnectDelayMs = 400;
      if (this._onStatus) this._onStatus("connected");
    });

    ws.addEventListener("message", (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg && msg.type === "telemetry" && this._onTelemetry) {
          this._onTelemetry(msg);
        }
      } catch {
        // Ignore non-JSON frame
      }
    });

    ws.addEventListener("close", () => {
      if (this._ws === ws) {
        this._ws = null;
      }
      if (this._onStatus) this._onStatus("disconnected");
      if (!this._stopped) {
        this._timer = setTimeout(() => this._connect(), this._reconnectDelayMs);
        this._reconnectDelayMs = Math.min(5000, Math.round(this._reconnectDelayMs * 1.6));
      }
    });

    ws.addEventListener("error", () => {
      // Close event handles reconnect cleanly.
    });
  }
}
