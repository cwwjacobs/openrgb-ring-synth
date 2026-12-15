/**
 * Live Band Meters component:
 * Real-time animated energy bars + crisp HIT onset indicators for every configured band,
 * plus live collapsible Hz range, gain, onset threshold, cooldown, and smoothing sliders.
 */

export function createBandMeters(container, handlers) {
  const expanded = new Set();
  const meterRefs = new Map();
  let currentBandIdsKey = "";
  let currentPresetId = null;

  function renderStructure(bands) {
    for (const ref of meterRefs.values()) {
      ref.clearDebounce();
    }
    container.textContent = "";
    meterRefs.clear();

    const list = document.createElement("div");
    list.className = "band-list";

    for (const band of bands) {
      const card = document.createElement("div");
      card.className = "band-card";

      const top = document.createElement("div");
      top.className = "band-top";

      const nameWrap = document.createElement("div");
      nameWrap.className = "band-name-wrap";
      const nameEl = document.createElement("span");
      nameEl.className = "band-name";
      nameEl.textContent = band.name;
      const hzEl = document.createElement("span");
      hzEl.className = "band-hz";
      hzEl.textContent = `${Math.round(band.low_hz)}–${Math.round(band.high_hz)} Hz`;
      nameWrap.append(nameEl, hzEl);

      const right = document.createElement("div");
      right.className = "band-right";

      const levelVal = document.createElement("span");
      levelVal.className = "value-mono";
      levelVal.textContent = "0%";

      const hitLamp = document.createElement("span");
      hitLamp.className = "hit-lamp";
      hitLamp.textContent = "HIT";

      const tuneBtn = document.createElement("button");
      tuneBtn.type = "button";
      tuneBtn.className = "btn btn--sm";
      tuneBtn.textContent = expanded.has(band.id) ? "Done" : "Adjust";

      right.append(levelVal, hitLamp, tuneBtn);
      top.append(nameWrap, right);

      const track = document.createElement("div");
      track.className = "meter-track";
      const fill = document.createElement("div");
      fill.className = "meter-fill";
      track.append(fill);

      const tuneGrid = document.createElement("div");
      tuneGrid.className = expanded.has(band.id) ? "band-tune-grid" : "band-tune-grid hidden";

      tuneBtn.addEventListener("click", () => {
        if (expanded.has(band.id)) {
          expanded.delete(band.id);
          tuneGrid.classList.add("hidden");
          tuneBtn.textContent = "Adjust";
        } else {
          expanded.add(band.id);
          tuneGrid.classList.remove("hidden");
          tuneBtn.textContent = "Done";
        }
      });

      let debounceTimer = null;
      const clearDebounce = () => {
        if (debounceTimer !== null) {
          clearTimeout(debounceTimer);
          debounceTimer = null;
        }
      };
      const schedulePatch = (patch) => {
        clearDebounce();
        debounceTimer = setTimeout(() => {
          debounceTimer = null;
          handlers.onPatchBand(band.id, patch);
        }, 75);
      };

      const makeNumberField = (label, value, min, max, step, unit, onChange) => {
        const wrap = document.createElement("label");
        wrap.className = "field";
        const head = document.createElement("span");
        head.className = "field-label";
        const lbl = document.createElement("span");
        lbl.textContent = label;
        const readout = document.createElement("span");
        readout.className = "value-mono";
        readout.textContent = `${value}${unit}`;
        head.append(lbl, readout);

        const input = document.createElement("input");
        input.type = "range";
        input.min = String(min);
        input.max = String(max);
        input.step = String(step);
        input.value = String(value);
        input.addEventListener("input", () => {
          const num = parseFloat(input.value);
          readout.textContent = `${step < 1 ? num.toFixed(2) : Math.round(num)}${unit}`;
          onChange(num);
        });

        wrap.append(head, input);
        return { wrap, input, readout };
      };

      const lowField = makeNumberField("From", Math.round(band.low_hz), 15, 12000, 5, " Hz", (val) => {
        const highVal = parseFloat(highField.input.value);
        if (val < highVal) {
          hzEl.textContent = `${Math.round(val)}–${Math.round(highVal)} Hz`;
          schedulePatch({ low_hz: val });
        }
      });

      const highField = makeNumberField("To", Math.round(band.high_hz), 30, 20000, 10, " Hz", (val) => {
        const lowVal = parseFloat(lowField.input.value);
        if (val > lowVal) {
          hzEl.textContent = `${Math.round(lowVal)}–${Math.round(val)} Hz`;
          schedulePatch({ high_hz: val });
        }
      });

      const gainField = makeNumberField("Gain", band.gain.toFixed(2), 0, 4, 0.05, "x", (val) => {
        schedulePatch({ gain: val });
      });

      const threshField = makeNumberField(
        "Hit threshold",
        band.onset_threshold.toFixed(2),
        1.05,
        3.0,
        0.05,
        "x",
        (val) => schedulePatch({ onset_threshold: val })
      );

      const coolField = makeNumberField(
        "Retrigger gap",
        Math.round(band.cooldown_ms),
        10,
        400,
        5,
        " ms",
        (val) => schedulePatch({ cooldown_ms: val })
      );

      const smoothField = makeNumberField(
        "Smoothing",
        band.smoothing.toFixed(2),
        0,
        0.95,
        0.02,
        "",
        (val) => schedulePatch({ smoothing: val })
      );

      tuneGrid.append(
        lowField.wrap,
        highField.wrap,
        gainField.wrap,
        threshField.wrap,
        coolField.wrap,
        smoothField.wrap
      );

      card.append(top, track, tuneGrid);
      list.append(card);

      meterRefs.set(band.id, {
        fill,
        levelVal,
        hitLamp,
        hzEl,
        clearDebounce,
        fields: {
          low: lowField,
          high: highField,
          gain: gainField,
          thresh: threshField,
          cool: coolField,
          smooth: smoothField,
        },
      });
    }

    container.append(list);
  }

  function syncField(field, rawValue, displayText, forceSync) {
    if (forceSync || document.activeElement !== field.input) {
      field.input.value = String(rawValue);
      field.readout.textContent = displayText;
    }
  }

  return {
    setBands(bands, presetId = null) {
      const list = bands || [];
      const presetChanged = presetId !== null && presetId !== currentPresetId;
      if (presetId !== null) {
        currentPresetId = presetId;
      }
      const key = list.map((b) => `${b.id}:${b.name}`).join("|");
      if (key !== currentBandIdsKey) {
        currentBandIdsKey = key;
        renderStructure(list);
      } else {
        for (const band of list) {
          const ref = meterRefs.get(band.id);
          if (!ref) continue;
          if (presetChanged) {
            ref.clearDebounce();
          }
          const lowVal = Math.round(band.low_hz);
          const highVal = Math.round(band.high_hz);
          const gainVal = Number(band.gain).toFixed(2);
          const threshVal = Number(band.onset_threshold).toFixed(2);
          const coolVal = Math.round(band.cooldown_ms);
          const smoothVal = Number(band.smoothing).toFixed(2);

          ref.hzEl.textContent = `${lowVal}–${highVal} Hz`;
          syncField(ref.fields.low, lowVal, `${lowVal} Hz`, presetChanged);
          syncField(ref.fields.high, highVal, `${highVal} Hz`, presetChanged);
          syncField(ref.fields.gain, gainVal, `${gainVal}x`, presetChanged);
          syncField(ref.fields.thresh, threshVal, `${threshVal}x`, presetChanged);
          syncField(ref.fields.cool, coolVal, `${coolVal} ms`, presetChanged);
          syncField(ref.fields.smooth, smoothVal, `${smoothVal}`, presetChanged);
        }
      }
    },
    updateTelemetry(telemetry) {
      if (!telemetry || !telemetry.bands) return;
      for (const [bandId, ref] of meterRefs.entries()) {
        const sig = telemetry.bands[bandId];
        if (!sig) continue;
        const pct = Math.max(0, Math.min(100, Math.round((sig.level || 0) * 100)));
        ref.fill.style.width = `${pct}%`;
        ref.levelVal.textContent = `${pct}%`;
        const hit = Boolean(sig.onset || sig.hit_recent);
        ref.hitLamp.classList.toggle("hit-lamp--active", hit);
      }
    },
  };
}
