/**
 * Top-level Studio application coordinator wiring modular UI components to
 * `/api/v1/*` REST mutations and `/ws` real-time telemetry frames.
 */

import { TelemetrySocket, api } from "./api.js";
import { createBandMeters } from "./components/bandMeters.js";
import { createLayerStack } from "./components/layerStack.js";
import { createMapperPanel } from "./components/mapperPanel.js";
import { createPresetBar } from "./components/presetBar.js";
import { createRingPreview } from "./components/ringPreview.js";
import { createStatusBar } from "./components/statusBar.js";
import { createThemePanel } from "./components/themePanel.js";

const statusBarHost = document.getElementById("status-bar");
const themeDrawerHost = document.getElementById("theme-drawer");
const presetBarHost = document.getElementById("preset-bar");
const ringPreviewHost = document.getElementById("ring-preview");
const bandMetersHost = document.getElementById("band-meters");
const layerStackHost = document.getElementById("layer-stack");
const mapperPanelHost = document.getElementById("mapper-panel");
const previewLedCountEl = document.getElementById("preview-led-count");
const previewSubtitleEl = document.getElementById("preview-subtitle");
const audioRmsEl = document.getElementById("audio-rms-readout");
const toastContainer = document.getElementById("toast-container");
const findFansBtn = document.getElementById("find-fans-btn");
const mapperDetails = document.getElementById("mapper-details");

let appState = null;
let pendingTelemetry = null;
let rafScheduled = false;
let lastMode = null;

function showToast(message, variant = "info") {
  const toast = document.createElement("div");
  toast.className = variant === "error"
    ? "toast toast--error"
    : variant === "ok"
      ? "toast toast--ok"
      : "toast";
  toast.textContent = message;
  toastContainer.append(toast);
  setTimeout(() => {
    toast.remove();
  }, 3400);
}

async function runAction(fn, successMessage = null) {
  try {
    await fn();
    if (successMessage) showToast(successMessage, "ok");
  } catch (err) {
    showToast(err && err.message ? err.message : String(err), "error");
  }
}

const themePanel = createThemePanel(themeDrawerHost);

const statusBar = createStatusBar(statusBarHost, {
  onMasterBrightness: (val) =>
    runAction(async () => {
      const res = await api.patchEngine({ master_brightness: val });
      applyFullState(res.state, { rebuildEditors: false });
    }),
  onGamma: (val) =>
    runAction(async () => {
      const res = await api.patchEngine({ gamma: val });
      applyFullState(res.state, { rebuildEditors: false });
    }),
  onToggleBlackout: (enabled) =>
    runAction(async () => {
      const res = await api.patchEngine({ blackout: enabled });
      applyFullState(res.state, { rebuildEditors: false });
    }, enabled ? "Blackout enabled" : "Blackout cleared"),
  onToggleThemeDrawer: () => themePanel.toggle(),
  onGoLive: () =>
    runAction(async () => {
      const res = await api.exitMapper();
      applyFullState(res.state);
    }, "Show is live"),
});

const presetBar = createPresetBar(presetBarHost, {
  onActivate: (id) =>
    runAction(async () => {
      const res = await api.activatePreset(id);
      applyFullState(res.state);
    }, `Scene loaded: ${id}`),
  onSave: (id) =>
    runAction(async () => {
      await api.savePreset(id);
      await refreshState();
    }, `Scene saved: ${id}`),
  onDuplicate: (sourceId, newId, newName) =>
    runAction(async () => {
      await api.duplicatePreset(sourceId, {
        new_id: newId,
        new_name: newName,
        overwrite: false,
        activate: true,
      });
      await refreshState();
    }, `New scene: ${newName}`),
  onDelete: (id) =>
    runAction(async () => {
      await api.deletePreset(id);
      await refreshState();
    }, `Scene deleted: ${id}`),
  onImport: (parsed) =>
    runAction(async () => {
      const res = await api.importPreset(parsed, { overwrite: true, activate: true });
      await refreshState();
      showToast(`Scene imported: ${res.preset.name}`, "ok");
    }),
  onError: (msg) => showToast(msg, "error"),
});

const ringPreview = createRingPreview(ringPreviewHost, {
  onProbeLed: (ledIdx) =>
    runAction(async () => {
      mapperPanel.setProbeLed(ledIdx);
      await api.probeMapper({
        mode: "single",
        led_index: ledIdx,
        color: mapperPanel.getProbeColor(),
      });
      await refreshState({ rebuildLayers: false });
    }),
});

const bandMeters = createBandMeters(bandMetersHost, {
  onPatchBand: (bandId, patch) =>
    runAction(async () => {
      const res = await api.patchBand(bandId, patch);
      if (appState) {
        appState.preset = res.preset;
        appState.dirty = true;
        presetBar.render(appState);
      }
    }),
});

const layerStack = createLayerStack(layerStackHost, {
  onAddLayer: (layer) =>
    runAction(async () => {
      await api.addLayer(layer);
      await refreshState();
    }, `Added ${layer.name}`),
  onPatchLayer: (layerId, patch) =>
    runAction(async () => {
      const res = await api.patchLayer(layerId, patch);
      if (appState) {
        appState.preset = res.preset;
        appState.dirty = true;
        presetBar.render(appState);
        // Only rebuild layer cards when structural fields change (enabled, type, secondary_color, name, zone_id, band_id, blend_mode)
        const structuralKeys = ["enabled", "type", "secondary_color", "zone_id", "band_id", "blend_mode"];
        if (structuralKeys.some((k) => k in patch)) {
          layerStack.render(appState);
        }
      }
    }),
  onDeleteLayer: (layerId) =>
    runAction(async () => {
      await api.deleteLayer(layerId);
      await refreshState();
    }, "FX removed"),
  onReorderLayers: (layerIds) =>
    runAction(async () => {
      await api.reorderLayers(layerIds);
      await refreshState();
    }),
});

const mapperPanel = createMapperPanel(mapperPanelHost, {
  onProbe: (payload) =>
    runAction(async () => {
      await api.probeMapper(payload);
      await refreshState({ rebuildLayers: false });
    }),
  onExitMapper: () =>
    runAction(async () => {
      const res = await api.exitMapper();
      applyFullState(res.state);
    }, "Show is live"),
  onSaveTopology: (topology) =>
    runAction(async () => {
      await api.saveTopology(topology, true);
      await refreshState();
    }, "Fan layout saved"),
  onError: (msg) => showToast(msg, "error"),
});

function applyFullState(state, { rebuildEditors = true, rebuildLayers = true } = {}) {
  appState = state;
  // Open the Patch panel when entering patch mode so its controls (and color key) are visible.
  if (mapperDetails && state.mode === "mapper" && lastMode !== "mapper") {
    mapperDetails.open = true;
  }
  lastMode = state.mode;
  if (previewLedCountEl && state.topology) {
    previewLedCountEl.textContent = `${state.topology.total_leds} LEDs`;
  }
  if (previewSubtitleEl) {
    previewSubtitleEl.textContent = state.mode === "mapper"
      ? "Patch mode: showing test lights"
      : "What your fans are showing";
  }
  ringPreview.setTopology(state.topology);
  presetBar.render(state);
  if (state.preset && state.preset.bands) {
    bandMeters.setBands(state.preset.bands, state.preset.id);
  }
  if (rebuildEditors) {
    if (rebuildLayers) {
      layerStack.render(state);
    }
    mapperPanel.render(state);
  }
  if (state.telemetry) {
    renderTelemetry(state.telemetry);
  }
}

async function refreshState(options = {}) {
  const state = await api.getState();
  applyFullState(state, options);
}

function renderTelemetry(telemetry) {
  statusBar.updateTelemetry(telemetry);
  ringPreview.updateTelemetry(telemetry);
  bandMeters.updateTelemetry(telemetry);
  if (audioRmsEl && telemetry.audio) {
    const pct = typeof telemetry.audio.rms === "number" ? Math.round(telemetry.audio.rms * 100) : 0;
    audioRmsEl.textContent = `Input ${pct}%`;
  }
}

function scheduleTelemetry(telemetry) {
  pendingTelemetry = telemetry;
  if (rafScheduled) return;
  rafScheduled = true;
  window.requestAnimationFrame(() => {
    rafScheduled = false;
    if (pendingTelemetry) {
      const frame = pendingTelemetry;
      pendingTelemetry = null;
      renderTelemetry(frame);
    }
  });
}

if (findFansBtn) {
  findFansBtn.addEventListener("click", () =>
    runAction(async () => {
      await api.probeMapper({ mode: "blocks", block_size: mapperPanel.getFinderBlock() });
      await refreshState({ rebuildLayers: false });
    }, "Fans lit in colors — see the key under Patch")
  );
}

// Keyboard shortcut: 'B' toggles blackout when not typing inside an input
window.addEventListener("keydown", (ev) => {
  const tag = ev.target && ev.target.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
  if ((ev.key === "b" || ev.key === "B") && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
    if (appState) {
      const next = !appState.blackout;
      runAction(async () => {
        const res = await api.patchEngine({ blackout: next });
        applyFullState(res.state, { rebuildEditors: false });
      }, next ? "Blackout enabled" : "Blackout cleared");
    }
  }
});

// Boot sequence
const wsClient = new TelemetrySocket({
  onTelemetry: (frame) => scheduleTelemetry(frame),
  onStatus: (status) => statusBar.updateWsStatus(status),
});

(async function boot() {
  try {
    await refreshState();
    wsClient.start();
  } catch (err) {
    showToast(`Failed to connect to engine API: ${err.message}`, "error");
  }
})();
