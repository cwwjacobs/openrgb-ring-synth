/**
 * Interactive LED Ring Mapper & Topology Editor component.
 * Supports entering/exiting Mapper Mode, Prev/Next single LED stepping, range probing,
 * saved ring probing, "Find my fans" color blocks, probe color selection, RingZone CRUD,
 * and atomic Topology save.
 */

import { fixtureLabel } from "./vocab.js";

const FINDER_COLOR_NAMES = {
  "#FF0000": "Red",
  "#00FF00": "Green",
  "#0000FF": "Blue",
  "#FFFF00": "Yellow",
  "#FF00FF": "Purple",
  "#00FFFF": "Cyan",
  "#FF8000": "Orange",
  "#FFFFFF": "White",
};

// LEDs in the first fan group of the current layout (Halo2 = 24); used as the finder block size.
export function ledsPerFan(topology) {
  const rings = (topology && topology.rings) || [];
  if (rings.length === 0) return 24;
  const firstGroup = rings[0].group;
  const count = rings
    .filter((r) => r.group === firstGroup)
    .reduce((n, r) => n + (r.led_indices ? r.led_indices.length : 0), 0);
  return count > 0 ? count : 24;
}

function parseLedIndicesText(raw) {
  const parts = String(raw)
    .split(",")
    .map((p) => p.trim())
    .filter(Boolean);
  const indices = [];
  for (const part of parts) {
    if (part.includes("-")) {
      const [aStr, bStr] = part.split("-").map((s) => s.trim());
      const start = parseInt(aStr, 10);
      const end = parseInt(bStr, 10);
      if (Number.isNaN(start) || Number.isNaN(end) || start < 0 || end < 0) {
        throw new Error(`Invalid LED range token: "${part}"`);
      }
      const step = start <= end ? 1 : -1;
      for (let i = start; step > 0 ? i <= end : i >= end; i += step) {
        indices.push(i);
      }
    } else {
      const idx = parseInt(part, 10);
      if (Number.isNaN(idx) || idx < 0) {
        throw new Error(`Invalid LED index: "${part}"`);
      }
      indices.push(idx);
    }
  }
  if (indices.length === 0) {
    throw new Error("LED indices cannot be empty");
  }
  return indices;
}

function formatLedIndices(indices) {
  if (!Array.isArray(indices) || indices.length === 0) return "";
  // Compact strictly contiguous ascending runs into "a-b"
  let contiguous = true;
  for (let i = 1; i < indices.length; i += 1) {
    if (indices[i] !== indices[i - 1] + 1) {
      contiguous = false;
      break;
    }
  }
  if (contiguous && indices.length >= 3) {
    return `${indices[0]}-${indices[indices.length - 1]}`;
  }
  return indices.join(",");
}

export function createMapperPanel(container, handlers) {
  let probeLed = 0;
  let rangeStart = 0;
  let rangeEnd = 7;
  let probeColor = "#FFFFFF";
  let selectedRingId = "";
  let draftTopology = null;
  let draftSignature = "";
  let lastState = null;
  let finderBlock = null;

  function cloneTopology(topo) {
    return {
      schema_version: topo.schema_version || 1,
      name: topo.name || "Custom Topology",
      description: topo.description || "",
      controller_name: topo.controller_name || "ASUS PRIME B550M-A WIFI II",
      zone_index: topo.zone_index ?? 1,
      total_leds: topo.total_leds ?? 24,
      rings: (topo.rings || []).map((r) => ({
        id: r.id,
        name: r.name,
        led_indices: [...r.led_indices],
        led_text: formatLedIndices(r.led_indices),
        is_ring: Boolean(r.is_ring),
        reverse: Boolean(r.reverse),
        start_offset: r.start_offset || 0,
        group: r.group || "default",
      })),
    };
  }

  function render(state) {
    lastState = state;
    container.textContent = "";
    if (!state || !state.topology) return;

    const topoSig = JSON.stringify(state.topology);
    if (!draftTopology || topoSig !== draftSignature) {
      draftTopology = cloneTopology(state.topology);
      draftSignature = topoSig;
    }

    const totalLeds = state.topology.total_leds || 24;
    probeLed = Math.max(0, Math.min(totalLeds - 1, probeLed));
    rangeStart = Math.max(0, Math.min(totalLeds - 1, rangeStart));
    rangeEnd = Math.max(rangeStart, Math.min(totalLeds - 1, rangeEnd));
    if (finderBlock === null) finderBlock = ledsPerFan(state.topology);
    finderBlock = Math.max(1, Math.min(totalLeds, finderBlock));

    const rings = state.topology.rings || [];
    if (rings.length > 0 && !rings.some((r) => r.id === selectedRingId)) {
      selectedRingId = rings[0].id;
    }

    const isMapper = state.mode === "mapper";
    const mapper = state.mapper || {};

    // Top Mapper Mode Banner
    const banner = document.createElement("div");
    banner.className = isMapper ? "mapper-banner mapper-banner--active" : "mapper-banner";

    const bannerInfo = document.createElement("div");
    const statusText = document.createElement("strong");
    statusText.textContent = isMapper ? "Patch mode — show is paused" : "Show is running";
    const detailText = document.createElement("p");
    detailText.className = "panel-subtitle";
    if (isMapper && mapper.probe_kind === "blocks") {
      detailText.textContent = `Find my fans: every ${mapper.block_size} LEDs in a new color — see the color key below.`;
    } else if (isMapper) {
      const lit = (mapper.highlighted_indices || []).join(", ");
      detailText.textContent = lit
        ? `Lit: LED ${lit}${mapper.sdk_pushed ? "" : " (preview only, not sent to the fans)"}`
        : "Nothing lit. Use the buttons below, or click an LED on the Stage.";
    } else {
      detailText.textContent = "Light LEDs one at a time to check which number is which on your fans.";
    }
    bannerInfo.append(statusText, detailText);

    const bannerActions = document.createElement("div");
    bannerActions.className = "probe-row";

    const colorWrap = document.createElement("label");
    colorWrap.className = "probe-row";
    const colorLbl = document.createElement("span");
    colorLbl.className = "value-mono";
    colorLbl.textContent = "Test color";
    const colorPicker = document.createElement("input");
    colorPicker.type = "color";
    colorPicker.value = probeColor.toLowerCase();
    colorPicker.addEventListener("input", () => {
      probeColor = colorPicker.value.toUpperCase();
    });
    colorWrap.append(colorLbl, colorPicker);

    const modeBtn = document.createElement("button");
    modeBtn.type = "button";
    modeBtn.className = isMapper ? "btn btn--primary" : "btn";
    modeBtn.textContent = isMapper ? "▶ Back to the show" : "Enter patch mode";
    modeBtn.addEventListener("click", () => {
      if (isMapper) {
        handlers.onExitMapper();
      } else {
        handlers.onProbe({ mode: "single", led_index: probeLed, color: probeColor });
      }
    });

    const clearBtn = document.createElement("button");
    clearBtn.type = "button";
    clearBtn.className = "btn btn--sm";
    clearBtn.textContent = "All off";
    clearBtn.addEventListener("click", () => {
      handlers.onProbe({ mode: "clear" });
    });

    bannerActions.append(colorWrap, clearBtn, modeBtn);
    banner.append(bannerInfo, bannerActions);
    container.append(banner);

    // "Find my fans": paint each LED block a distinct color to reveal physical chain order.
    const finder = document.createElement("div");
    finder.className = "probe-box finder-box";
    const finderTitle = document.createElement("h3");
    finderTitle.className = "probe-box-title";
    finderTitle.textContent = "Find my fans";
    const finderHelp = document.createElement("p");
    finderHelp.className = "finder-help";
    finderHelp.textContent =
      "Lights each fan's worth of LEDs in its own color. Look at your case and match each color to a fan. " +
      "A fan showing two colors means the LEDs-per-fan number is off. A color you can't find means no fan is there.";
    const finderRow = document.createElement("div");
    finderRow.className = "probe-row";
    const blockLabel = document.createElement("label");
    blockLabel.className = "probe-row";
    const blockText = document.createElement("span");
    blockText.textContent = "LEDs per fan";
    const blockInput = document.createElement("input");
    blockInput.type = "number";
    blockInput.className = "input input--sm input--mono finder-block-input";
    blockInput.min = "1";
    blockInput.max = String(totalLeds);
    blockInput.value = String(finderBlock);
    blockInput.addEventListener("change", () => {
      const v = parseInt(blockInput.value, 10);
      if (!Number.isNaN(v)) finderBlock = Math.max(1, Math.min(totalLeds, v));
      blockInput.value = String(finderBlock);
    });
    blockLabel.append(blockText, blockInput);
    const finderBtn = document.createElement("button");
    finderBtn.type = "button";
    finderBtn.className = "btn btn--primary";
    finderBtn.textContent = "Light up the colors";
    finderBtn.addEventListener("click", () => {
      handlers.onProbe({ mode: "blocks", block_size: finderBlock });
    });
    finderRow.append(blockLabel, finderBtn);
    finder.append(finderTitle, finderHelp, finderRow);

    if (isMapper && mapper.probe_kind === "blocks" && Array.isArray(mapper.block_colors) && mapper.block_size) {
      const ringOfLed = new Map();
      for (const ring of rings) {
        for (const idx of ring.led_indices || []) ringOfLed.set(idx, ring);
      }
      const key = document.createElement("ul");
      key.className = "finder-key";
      for (let start = 0, b = 0; start < totalLeds; start += mapper.block_size, b += 1) {
        const end = Math.min(totalLeds, start + mapper.block_size) - 1;
        const hex = String(mapper.block_colors[b % mapper.block_colors.length]).toUpperCase();
        const li = document.createElement("li");
        const swatch = document.createElement("span");
        swatch.className = "finder-swatch";
        swatch.style.background = hex;
        const name = document.createElement("strong");
        name.textContent = FINDER_COLOR_NAMES[hex] || hex;
        const range = document.createElement("span");
        const ring = ringOfLed.get(start);
        range.textContent = ` LEDs ${start}–${end}` + (ring ? ` · on screen: ${fixtureLabel(ring.group)}` : "");
        li.append(swatch, name, range);
        key.append(li);
      }
      finder.append(key);
    }
    container.append(finder);

    // Probe Toolboxes
    const probeGrid = document.createElement("div");
    probeGrid.className = "mapper-probe-grid";

    // 1. Single LED Stepper
    const singleBox = document.createElement("div");
    singleBox.className = "probe-box";
    const singleTitle = document.createElement("h3");
    singleTitle.className = "probe-box-title";
    singleTitle.textContent = `One LED (0–${totalLeds - 1})`;
    const singleRow = document.createElement("div");
    singleRow.className = "probe-row";

    const prevBtn = document.createElement("button");
    prevBtn.type = "button";
    prevBtn.className = "btn btn--sm";
    prevBtn.textContent = "◀ Prev";
    prevBtn.addEventListener("click", () => {
      probeLed = (probeLed - 1 + totalLeds) % totalLeds;
      ledInput.value = String(probeLed);
      handlers.onProbe({ mode: "single", led_index: probeLed, color: probeColor });
    });

    const ledInput = document.createElement("input");
    ledInput.type = "number";
    ledInput.className = "input input--sm input--mono";
    ledInput.style.width = "72px";
    ledInput.min = "0";
    ledInput.max = String(totalLeds - 1);
    ledInput.value = String(probeLed);
    ledInput.addEventListener("change", () => {
      const val = parseInt(ledInput.value, 10);
      if (!Number.isNaN(val)) {
        probeLed = Math.max(0, Math.min(totalLeds - 1, val));
        ledInput.value = String(probeLed);
      }
    });

    const nextBtn = document.createElement("button");
    nextBtn.type = "button";
    nextBtn.className = "btn btn--sm";
    nextBtn.textContent = "Next ▶";
    nextBtn.addEventListener("click", () => {
      probeLed = (probeLed + 1) % totalLeds;
      ledInput.value = String(probeLed);
      handlers.onProbe({ mode: "single", led_index: probeLed, color: probeColor });
    });

    const probeSingleBtn = document.createElement("button");
    probeSingleBtn.type = "button";
    probeSingleBtn.className = "btn btn--sm btn--primary";
    probeSingleBtn.textContent = "Light it";
    probeSingleBtn.addEventListener("click", () => {
      handlers.onProbe({ mode: "single", led_index: probeLed, color: probeColor });
    });

    singleRow.append(prevBtn, ledInput, nextBtn, probeSingleBtn);
    singleBox.append(singleTitle, singleRow);

    // 2. Contiguous Range Probe
    const rangeBox = document.createElement("div");
    rangeBox.className = "probe-box";
    const rangeTitle = document.createElement("h3");
    rangeTitle.className = "probe-box-title";
    rangeTitle.textContent = "A range of LEDs";
    const rangeRow = document.createElement("div");
    rangeRow.className = "probe-row";

    const startInp = document.createElement("input");
    startInp.type = "number";
    startInp.className = "input input--sm input--mono";
    startInp.style.width = "68px";
    startInp.min = "0";
    startInp.max = String(totalLeds - 1);
    startInp.value = String(rangeStart);
    startInp.addEventListener("change", () => {
      const v = parseInt(startInp.value, 10);
      if (!Number.isNaN(v)) rangeStart = Math.max(0, Math.min(totalLeds - 1, v));
    });

    const dash = document.createElement("span");
    dash.textContent = "to";

    const endInp = document.createElement("input");
    endInp.type = "number";
    endInp.className = "input input--sm input--mono";
    endInp.style.width = "68px";
    endInp.min = "0";
    endInp.max = String(totalLeds - 1);
    endInp.value = String(rangeEnd);
    endInp.addEventListener("change", () => {
      const v = parseInt(endInp.value, 10);
      if (!Number.isNaN(v)) rangeEnd = Math.max(0, Math.min(totalLeds - 1, v));
    });

    const probeRangeBtn = document.createElement("button");
    probeRangeBtn.type = "button";
    probeRangeBtn.className = "btn btn--sm";
    probeRangeBtn.textContent = "Light range";
    probeRangeBtn.addEventListener("click", () => {
      handlers.onProbe({
        mode: "range",
        start_index: rangeStart,
        end_index: rangeEnd,
        color: probeColor,
      });
    });

    rangeRow.append(startInp, dash, endInp, probeRangeBtn);
    rangeBox.append(rangeTitle, rangeRow);

    // 3. Saved Ring Probe
    const ringBox = document.createElement("div");
    ringBox.className = "probe-box";
    const ringTitle = document.createElement("h3");
    ringTitle.className = "probe-box-title";
    ringTitle.textContent = "A whole ring";
    const ringRow = document.createElement("div");
    ringRow.className = "probe-row";

    const ringSel = document.createElement("select");
    ringSel.className = "select select--sm";
    for (const ring of rings) {
      const opt = document.createElement("option");
      opt.value = ring.id;
      opt.textContent = `${ring.name} (${ring.led_indices.length} LEDs)`;
      if (ring.id === selectedRingId) opt.selected = true;
      ringSel.append(opt);
    }
    ringSel.addEventListener("change", () => {
      selectedRingId = ringSel.value;
    });

    const probeRingBtn = document.createElement("button");
    probeRingBtn.type = "button";
    probeRingBtn.className = "btn btn--sm";
    probeRingBtn.textContent = "Light ring";
    probeRingBtn.disabled = rings.length === 0;
    probeRingBtn.addEventListener("click", () => {
      if (selectedRingId) {
        handlers.onProbe({ mode: "ring", ring_id: selectedRingId, color: probeColor });
      }
    });

    ringRow.append(ringSel, probeRingBtn);
    ringBox.append(ringTitle, ringRow);

    probeGrid.append(singleBox, rangeBox, ringBox);
    container.append(probeGrid);

    // Topology Editor
    const editor = document.createElement("div");
    editor.className = "topo-editor";

    const editorHeader = document.createElement("div");
    editorHeader.className = "layer-card-header";
    const editorTitle = document.createElement("strong");
    editorTitle.textContent = "Fan layout";
    const editorActions = document.createElement("div");
    editorActions.className = "probe-row";

    const addRingBtn = document.createElement("button");
    addRingBtn.type = "button";
    addRingBtn.className = "btn btn--sm";
    addRingBtn.textContent = "+ Add ring";
    addRingBtn.addEventListener("click", () => {
      const nextNum = draftTopology.rings.length + 1;
      draftTopology.rings.push({
        id: `ring_${nextNum}`,
        name: `Ring ${nextNum}`,
        led_indices: [0],
        led_text: "0",
        is_ring: true,
        reverse: false,
        start_offset: 0,
        group: "halo2_fan_1",
      });
      render(lastState);
    });

    const saveTopoBtn = document.createElement("button");
    saveTopoBtn.type = "button";
    saveTopoBtn.className = "btn btn--sm btn--primary";
    saveTopoBtn.textContent = "Save layout";
    saveTopoBtn.addEventListener("click", () => {
      try {
        const payload = {
          schema_version: draftTopology.schema_version || 1,
          name: draftTopology.name.trim() || "Custom Topology",
          description: draftTopology.description || "",
          controller_name: draftTopology.controller_name.trim(),
          zone_index: parseInt(String(draftTopology.zone_index), 10),
          total_leds: parseInt(String(draftTopology.total_leds), 10),
          rings: draftTopology.rings.map((r) => ({
            id: r.id.trim(),
            name: r.name.trim() || r.id.trim(),
            led_indices: parseLedIndicesText(r.led_text),
            is_ring: Boolean(r.is_ring),
            reverse: Boolean(r.reverse),
            start_offset: parseInt(String(r.start_offset || 0), 10),
            group: r.group.trim() || "default",
          })),
        };
        handlers.onSaveTopology(payload);
      } catch (err) {
        handlers.onError(err.message);
      }
    });

    editorActions.append(addRingBtn, saveTopoBtn);
    editorHeader.append(editorTitle, editorActions);
    editor.append(editorHeader);

    // Controller / Zone / Total LEDs metadata inputs
    const metaGrid = document.createElement("div");
    metaGrid.className = "topo-meta-grid";

    const makeTextField = (label, value, type, onChange) => {
      const f = document.createElement("label");
      f.className = "field";
      const l = document.createElement("span");
      l.className = "field-label";
      l.textContent = label;
      const inp = document.createElement("input");
      inp.className = type === "number" ? "input input--sm input--mono" : "input input--sm";
      inp.type = type;
      inp.value = String(value);
      inp.addEventListener("input", () => onChange(inp.value));
      f.append(l, inp);
      return f;
    };

    metaGrid.append(
      makeTextField("Controller", draftTopology.controller_name, "text", (v) => {
        draftTopology.controller_name = v;
      }),
      makeTextField("Header (zone #)", draftTopology.zone_index, "number", (v) => {
        draftTopology.zone_index = parseInt(v, 10) || 0;
      }),
      makeTextField("Total LEDs", draftTopology.total_leds, "number", (v) => {
        draftTopology.total_leds = parseInt(v, 10) || 1;
      })
    );
    editor.append(metaGrid);

    // Ring rows
    const ringList = document.createElement("div");
    ringList.className = "ring-editor-list";

    draftTopology.rings.forEach((ring, rIdx) => {
      const row = document.createElement("div");
      row.className = "ring-editor-row";

      row.append(
        makeTextField("ID", ring.id, "text", (v) => { ring.id = v; }),
        makeTextField("Name", ring.name, "text", (v) => { ring.name = v; }),
        makeTextField("LEDs (e.g. 0-7)", ring.led_text, "text", (v) => { ring.led_text = v; }),
        makeTextField("Fan", ring.group, "text", (v) => { ring.group = v; }),
        makeTextField("Start offset", ring.start_offset, "number", (v) => {
          ring.start_offset = parseInt(v, 10) || 0;
        })
      );

      const flagsWrap = document.createElement("div");
      flagsWrap.className = "probe-row";

      const ringCheck = document.createElement("label");
      ringCheck.className = "checkbox-row";
      const cbRing = document.createElement("input");
      cbRing.type = "checkbox";
      cbRing.checked = ring.is_ring;
      cbRing.addEventListener("change", () => { ring.is_ring = cbRing.checked; });
      ringCheck.append(cbRing, document.createTextNode("Loops"));

      const revCheck = document.createElement("label");
      revCheck.className = "checkbox-row";
      const cbRev = document.createElement("input");
      cbRev.type = "checkbox";
      cbRev.checked = ring.reverse;
      cbRev.addEventListener("change", () => { ring.reverse = cbRev.checked; });
      revCheck.append(cbRev, document.createTextNode("Reversed"));

      const removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.className = "btn btn--icon btn--danger";
      removeBtn.textContent = "✕";
      removeBtn.title = "Delete this ring";
      removeBtn.addEventListener("click", () => {
        draftTopology.rings.splice(rIdx, 1);
        render(lastState);
      });

      flagsWrap.append(ringCheck, revCheck, removeBtn);
      row.append(flagsWrap);
      ringList.append(row);
    });

    editor.append(ringList);

    if (Array.isArray(state.topology_warnings) && state.topology_warnings.length > 0) {
      const warnList = document.createElement("ul");
      warnList.className = "warning-list";
      for (const w of state.topology_warnings) {
        const li = document.createElement("li");
        li.textContent = w;
        warnList.append(li);
      }
      editor.append(warnList);
    }

    container.append(editor);
  }

  return {
    render,
    setProbeLed(idx) {
      probeLed = idx;
    },
    getProbeColor() {
      return probeColor;
    },
    getFinderBlock() {
      return finderBlock ?? (lastState ? ledsPerFan(lastState.topology) : 24);
    },
  };
}
