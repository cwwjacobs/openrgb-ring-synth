/**
 * Dynamic Modular Layer Stack Editor component.
 * Renders layer add menu and per-layer parameter controls directly from
 * `registry.describe_all()` schemas (`state.layer_types`).
 */

import {
  blendLabel,
  choiceLabel,
  fixtureLabel,
  formatParam,
  fxTypeLabel,
  isPrimaryParam,
  paramLabel,
} from "./vocab.js";

function buildZoneOptions(topology) {
  const options = [
    { value: "all", label: "All fans" },
    { value: "role:inner", label: "All inner hubs" },
    { value: "role:outer", label: "All outer halos" },
  ];
  const rings = (topology && topology.rings) || [];
  const groups = new Set();
  for (const ring of rings) {
    if (ring.group) groups.add(ring.group);
  }
  for (const grp of Array.from(groups).sort()) {
    options.push({ value: `group:${grp}`, label: `${fixtureLabel(grp)} — whole fan` });
  }
  for (const ring of rings) {
    options.push({ value: ring.id, label: `${ring.name} only` });
  }
  return options;
}

export function createLayerStack(container, handlers) {
  let selectedNewType = "audio_comet";
  // Layer ids whose fine-tuning sliders are expanded (survives re-renders).
  const expandedLayers = new Set();

  function render(state) {
    container.textContent = "";
    if (!state || !state.preset) return;

    const layerTypes = state.layer_types || [];
    const metaByType = new Map(layerTypes.map((m) => [m.layer_type, m]));
    if (layerTypes.length > 0 && !metaByType.has(selectedNewType)) {
      selectedNewType = layerTypes[0].layer_type;
    }

    // Add Layer Toolbar
    const toolbar = document.createElement("div");
    toolbar.className = "layer-toolbar";

    const typeSelect = document.createElement("select");
    typeSelect.className = "select";
    typeSelect.setAttribute("aria-label", "Select layer type to add");
    for (const meta of layerTypes) {
      const opt = document.createElement("option");
      opt.value = meta.layer_type;
      opt.textContent = fxTypeLabel(meta.layer_type, meta.display_name);
      if (meta.layer_type === selectedNewType) opt.selected = true;
      typeSelect.append(opt);
    }
    typeSelect.addEventListener("change", () => {
      selectedNewType = typeSelect.value;
    });

    const addBtn = document.createElement("button");
    addBtn.type = "button";
    addBtn.className = "btn btn--primary";
    addBtn.textContent = "+ Add FX";
    addBtn.addEventListener("click", () => {
      const meta = metaByType.get(selectedNewType);
      const firstBand = (state.preset.bands && state.preset.bands[0] && state.preset.bands[0].id) || null;
      handlers.onAddLayer({
        type: selectedNewType,
        name: fxTypeLabel(selectedNewType, meta && meta.display_name),
        zone_id: "all",
        band_id: meta && meta.supports_band ? firstBand : null,
        color: "#38A6FF",
        brightness_cap: 0.9,
        blend_mode: (meta && meta.default_blend_mode) || "replace",
      });
    });

    const countBadge = document.createElement("span");
    countBadge.className = "badge badge--mono";
    countBadge.textContent = `${state.preset.layers.length} layers`;

    toolbar.append(typeSelect, addBtn, countBadge);
    container.append(toolbar);

    const layers = state.preset.layers || [];
    if (layers.length === 0) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.textContent = "This scene has no FX yet. Pick one above and hit + Add FX.";
      container.append(empty);
      return;
    }

    const zoneOptions = buildZoneOptions(state.topology);
    const blendModes = state.blend_modes || ["replace", "fade_black"];
    const bands = state.preset.bands || [];

    const list = document.createElement("div");
    list.className = "layer-list";

    layers.forEach((layer, idx) => {
      const meta = metaByType.get(layer.type);
      const card = document.createElement("article");
      card.className = layer.enabled ? "layer-card" : "layer-card layer-card--muted";
      card.style.borderLeftColor = layer.color || "#38A6FF";

      // Header: Enable checkbox, editable name, type badge, reorder & delete buttons
      const header = document.createElement("div");
      header.className = "layer-card-header";

      const titleGroup = document.createElement("div");
      titleGroup.className = "layer-title-group";

      const enableBox = document.createElement("input");
      enableBox.type = "checkbox";
      enableBox.checked = Boolean(layer.enabled);
      enableBox.title = "On / mute this FX";
      enableBox.addEventListener("change", () => {
        card.isConnected && handlers.onPatchLayer(layer.id, { enabled: enableBox.checked });
        card.classList.toggle("layer-card--muted", !enableBox.checked);
      });

      const nameInput = document.createElement("input");
      nameInput.type = "text";
      nameInput.className = "input input--sm layer-name-input";
      nameInput.value = layer.name || layer.id;
      nameInput.addEventListener("change", () => {
        const trimmed = nameInput.value.trim();
        if (trimmed) {
          card.isConnected && handlers.onPatchLayer(layer.id, { name: trimmed });
        }
      });

      const typeBadge = document.createElement("span");
      typeBadge.className = "badge badge--mono";
      typeBadge.textContent = fxTypeLabel(layer.type, meta && meta.display_name);

      titleGroup.append(enableBox, nameInput, typeBadge);

      const actions = document.createElement("div");
      actions.className = "layer-actions";

      const upBtn = document.createElement("button");
      upBtn.type = "button";
      upBtn.className = "btn btn--icon";
      upBtn.textContent = "↑";
      upBtn.title = "Move up (drawn underneath the FX below it)";
      upBtn.disabled = idx === 0;
      upBtn.addEventListener("click", () => {
        const ids = layers.map((l) => l.id);
        [ids[idx - 1], ids[idx]] = [ids[idx], ids[idx - 1]];
        handlers.onReorderLayers(ids);
      });

      const downBtn = document.createElement("button");
      downBtn.type = "button";
      downBtn.className = "btn btn--icon";
      downBtn.textContent = "↓";
      downBtn.title = "Move down (drawn on top of the FX above it)";
      downBtn.disabled = idx === layers.length - 1;
      downBtn.addEventListener("click", () => {
        const ids = layers.map((l) => l.id);
        [ids[idx], ids[idx + 1]] = [ids[idx + 1], ids[idx]];
        handlers.onReorderLayers(ids);
      });

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn btn--icon btn--danger";
      delBtn.textContent = "✕";
      delBtn.title = "Remove this FX";
      delBtn.addEventListener("click", () => handlers.onDeleteLayer(layer.id));

      actions.append(upBtn, downBtn, delBtn);
      header.append(titleGroup, actions);

      // Core Controls Grid: Color, optional Secondary Color, Brightness Cap, Zone, Blend Mode, Band
      const coreGrid = document.createElement("div");
      coreGrid.className = "layer-core-grid";

      // Locked Color Picker
      const colorField = document.createElement("div");
      colorField.className = "field";
      const colorLbl = document.createElement("span");
      colorLbl.className = "field-label";
      colorLbl.textContent = "Color";
      const colorRow = document.createElement("div");
      colorRow.className = "color-field-row";
      const colorPicker = document.createElement("input");
      colorPicker.type = "color";
      colorPicker.value = (layer.color || "#38A6FF").toLowerCase();
      const hexTag = document.createElement("span");
      hexTag.className = "value-mono hidden";
      hexTag.textContent = (layer.color || "#38A6FF").toUpperCase();
      let colorDebounce = null;
      colorPicker.addEventListener("input", () => {
        const hex = colorPicker.value.toUpperCase();
        hexTag.textContent = hex;
        card.style.borderLeftColor = hex;
        clearTimeout(colorDebounce);
        colorDebounce = setTimeout(() => card.isConnected && handlers.onPatchLayer(layer.id, { color: hex }), 55);
      });
      colorRow.append(colorPicker, hexTag);
      colorField.append(colorLbl, colorRow);
      coreGrid.append(colorField);

      // Optional Secondary Color
      if (meta && meta.supports_secondary_color) {
        const secField = document.createElement("div");
        secField.className = "field";
        const secLbl = document.createElement("span");
        secLbl.className = "field-label";
        secLbl.textContent = "Hit color";
        const secRow = document.createElement("div");
        secRow.className = "color-field-row";
        const secPicker = document.createElement("input");
        secPicker.type = "color";
        secPicker.value = (layer.secondary_color || layer.color || "#FFFFFF").toLowerCase();
        const secToggle = document.createElement("button");
        secToggle.type = "button";
        secToggle.className = "btn btn--sm";
        secToggle.textContent = layer.secondary_color ? "Clear" : "Off";
        secPicker.addEventListener("change", () => {
          card.isConnected && handlers.onPatchLayer(layer.id, { secondary_color: secPicker.value.toUpperCase() });
        });
        secToggle.addEventListener("click", () => {
          card.isConnected && handlers.onPatchLayer(layer.id, {
            secondary_color: layer.secondary_color ? null : secPicker.value.toUpperCase(),
          });
        });
        secRow.append(secPicker, secToggle);
        secField.append(secLbl, secRow);
        coreGrid.append(secField);
      }

      // Per-layer Brightness Cap
      const capField = document.createElement("label");
      capField.className = "field";
      const capHead = document.createElement("span");
      capHead.className = "field-label";
      const capTitle = document.createElement("span");
      capTitle.textContent = "Intensity";
      const capVal = document.createElement("span");
      capVal.className = "value-mono";
      capVal.textContent = `${Math.round((layer.brightness_cap ?? 1.0) * 100)}%`;
      capHead.append(capTitle, capVal);
      const capInput = document.createElement("input");
      capInput.type = "range";
      capInput.min = "0";
      capInput.max = "1";
      capInput.step = "0.01";
      capInput.value = String(layer.brightness_cap ?? 1.0);
      let capTimer = null;
      capInput.addEventListener("input", () => {
        const v = parseFloat(capInput.value);
        capVal.textContent = `${Math.round(v * 100)}%`;
        clearTimeout(capTimer);
        capTimer = setTimeout(() => card.isConnected && handlers.onPatchLayer(layer.id, { brightness_cap: v }), 55);
      });
      capField.append(capHead, capInput);
      coreGrid.append(capField);

      // Zone Selector
      const zoneField = document.createElement("label");
      zoneField.className = "field";
      const zoneLbl = document.createElement("span");
      zoneLbl.className = "field-label";
      zoneLbl.textContent = "Where";
      const zoneSel = document.createElement("select");
      zoneSel.className = "select select--sm";
      const effectiveZone = zoneOptions.some(o => o.value === layer.zone_id)
        ? layer.zone_id : ({inner_ring:'role:inner',outer_ring:'role:outer'}[layer.zone_id] || layer.zone_id);
      const hasZone = zoneOptions.some((o) => o.value === effectiveZone);
      if (!hasZone) {
        const opt = document.createElement("option");
        opt.value = layer.zone_id;
        opt.textContent = `⚠ Not found (${layer.zone_id})`;
        opt.selected = true;
        zoneSel.append(opt);
      }
      for (const optDef of zoneOptions) {
        const opt = document.createElement("option");
        opt.value = optDef.value;
        opt.textContent = optDef.label;
        if (optDef.value === effectiveZone) opt.selected = true;
        zoneSel.append(opt);
      }
      zoneSel.addEventListener("change", () => {
        card.isConnected && handlers.onPatchLayer(layer.id, { zone_id: zoneSel.value });
      });
      zoneField.append(zoneLbl, zoneSel);
      coreGrid.append(zoneField);

      // Blend Mode Selector
      const blendField = document.createElement("label");
      blendField.className = "field";
      const blendLbl = document.createElement("span");
      blendLbl.className = "field-label";
      blendLbl.textContent = "Transition";
      const blendSel = document.createElement("select");
      blendSel.className = "select select--sm";
      for (const bm of blendModes) {
        const opt = document.createElement("option");
        opt.value = bm;
        opt.textContent = blendLabel(bm);
        if (bm === layer.blend_mode) opt.selected = true;
        blendSel.append(opt);
      }
      blendSel.addEventListener("change", () => {
        card.isConnected && handlers.onPatchLayer(layer.id, { blend_mode: blendSel.value });
      });
      blendField.append(blendLbl, blendSel);
      // Transition lives with the advanced settings (appended below).

      // Audio Band Selector
      if (!meta || meta.supports_band) {
        const bandField = document.createElement("label");
        bandField.className = "field";
        const bandLbl = document.createElement("span");
        bandLbl.className = "field-label";
        bandLbl.textContent = "Reacts to";
        const bandSel = document.createElement("select");
        bandSel.className = "select select--sm";
        const noneOpt = document.createElement("option");
        noneOpt.value = "";
        noneOpt.textContent = "Nothing (steady)";
        if (!layer.band_id) noneOpt.selected = true;
        bandSel.append(noneOpt);
        for (const b of bands) {
          const opt = document.createElement("option");
          opt.value = b.id;
          opt.textContent = b.name;
          if (b.id === layer.band_id) opt.selected = true;
          bandSel.append(opt);
        }
        bandSel.addEventListener("change", () => {
          card.isConnected && handlers.onPatchLayer(layer.id, { band_id: bandSel.value || null });
        });
        bandField.append(bandLbl, bandSel);
        coreGrid.append(bandField);
      }

      card.append(header, coreGrid);

      // Schema parameter controls: key ones up front, the rest under "More settings".
      const primaryGrid = document.createElement("div");
      primaryGrid.className = "layer-core-grid";
      const paramsGrid = document.createElement("div");
      paramsGrid.className = "layer-params-grid";
      paramsGrid.append(blendField);
      let advancedCount = 1;

      if (meta && Array.isArray(meta.params)) {
        for (const schema of meta.params) {
          const primary = isPrimaryParam(layer.type, schema.name);
          if (!primary) advancedCount += 1;
          const grid = primary ? primaryGrid : paramsGrid;
          const labelText = paramLabel(layer.type, schema);
          const currentVal = layer.params && schema.name in layer.params
            ? layer.params[schema.name]
            : schema.default;

          if (schema.type === "bool") {
            const label = document.createElement("label");
            label.className = "checkbox-row";
            label.title = schema.description || "";
            const cb = document.createElement("input");
            cb.type = "checkbox";
            cb.checked = Boolean(currentVal);
            cb.addEventListener("change", () => {
              card.isConnected && handlers.onPatchLayer(layer.id, { params: { [schema.name]: cb.checked } });
            });
            const text = document.createElement("span");
            text.textContent = labelText;
            label.append(cb, text);
            grid.append(label);
            continue;
          }

          if (schema.type === "enum" || (schema.choices && schema.choices.length > 0)) {
            const field = document.createElement("label");
            field.className = "field";
            field.title = schema.description || "";
            const lbl = document.createElement("span");
            lbl.className = "field-label";
            lbl.textContent = labelText;
            const sel = document.createElement("select");
            sel.className = "select select--sm";
            for (const choice of schema.choices) {
              const opt = document.createElement("option");
              opt.value = JSON.stringify(choice);
              opt.textContent = choiceLabel(schema, choice);
              if (choice === currentVal) opt.selected = true;
              sel.append(opt);
            }
            sel.addEventListener("change", () => {
              const parsedChoice = JSON.parse(sel.value);
              card.isConnected && handlers.onPatchLayer(layer.id, { params: { [schema.name]: parsedChoice } });
            });
            field.append(lbl, sel);
            grid.append(field);
            continue;
          }

          if ((schema.type === "float" || schema.type === "int") && !schema.nullable && schema.min !== null && schema.max !== null) {
            const field = document.createElement("label");
            field.className = "field";
            field.title = schema.description || "";
            const head = document.createElement("span");
            head.className = "field-label";
            const lbl = document.createElement("span");
            lbl.textContent = labelText;
            const readout = document.createElement("span");
            readout.className = "value-mono";
            readout.textContent = formatParam(schema, currentVal);
            head.append(lbl, readout);

            const slider = document.createElement("input");
            slider.type = "range";
            slider.min = String(schema.min);
            slider.max = String(schema.max);
            slider.step = String(schema.step ?? (schema.type === "int" ? 1 : 0.05));
            slider.value = String(currentVal);

            let paramTimer = null;
            slider.addEventListener("input", () => {
              const num = schema.type === "int"
                ? parseInt(slider.value, 10)
                : parseFloat(slider.value);
              readout.textContent = formatParam(schema, num);
              clearTimeout(paramTimer);
              paramTimer = setTimeout(() => {
                card.isConnected && handlers.onPatchLayer(layer.id, { params: { [schema.name]: num } });
              }, 55);
            });

            field.append(head, slider);
            grid.append(field);
            continue;
          }

          // Fallback for nullable int (e.g., Sparkle seed) or string
          const field = document.createElement("label");
          field.className = "field";
          field.title = schema.description || "";
          const lbl = document.createElement("span");
          lbl.className = "field-label";
          lbl.textContent = labelText;
          const inp = document.createElement("input");
          inp.className = "input input--sm input--mono";
          inp.type = schema.type === "int" || schema.type === "float" ? "number" : "text";
          inp.placeholder = schema.nullable ? "null (auto)" : "";
          inp.value = currentVal === null || currentVal === undefined ? "" : String(currentVal);
          inp.addEventListener("change", () => {
            const rawText = inp.value.trim();
            if (rawText === "" && schema.nullable) {
              card.isConnected && handlers.onPatchLayer(layer.id, { params: { [schema.name]: null } });
              return;
            }
            let val = rawText;
            if (schema.type === "int") {
              val = parseInt(rawText, 10);
              if (Number.isNaN(val)) return;
            } else if (schema.type === "float") {
              val = parseFloat(rawText);
              if (Number.isNaN(val)) return;
            }
            card.isConnected && handlers.onPatchLayer(layer.id, { params: { [schema.name]: val } });
          });
          field.append(lbl, inp);
          grid.append(field);
        }

      }

      if (primaryGrid.childElementCount > 0) card.append(primaryGrid);

      const moreBtn = document.createElement("button");
      moreBtn.type = "button";
      moreBtn.className = "btn btn--sm layer-more-btn";
      const syncMore = () => {
        const open = expandedLayers.has(layer.id);
        paramsGrid.classList.toggle("hidden", !open);
        moreBtn.textContent = open ? "▾ Fewer settings" : `▸ More settings (${advancedCount})`;
      };
      moreBtn.addEventListener("click", () => {
        if (expandedLayers.has(layer.id)) {
          expandedLayers.delete(layer.id);
        } else {
          expandedLayers.add(layer.id);
        }
        syncMore();
      });
      syncMore();

      card.append(moreBtn, paramsGrid);

      list.append(card);
    });

    container.append(list);
  }

  return { render };
}
