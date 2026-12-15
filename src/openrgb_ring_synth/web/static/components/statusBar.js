/**
 * Status Bar component: PipeWire audio pill, OpenRGB SDK pill, FPS readout,
 * Master Brightness, Gamma, instant Blackout toggle, and Theme drawer trigger.
 */

export function createStatusBar(container, handlers) {
  container.textContent = "";

  const brandGroup = document.createElement("div");
  brandGroup.className = "brand-group";

  const brandMark = document.createElement("div");
  brandMark.className = "brand-mark";
  brandMark.textContent = "H²";

  const brandText = document.createElement("div");
  const title = document.createElement("h1");
  title.className = "brand-title";
  title.textContent = "Ring Synth";
  const sub = document.createElement("p");
  sub.className = "brand-sub";
  sub.textContent = "";
  brandText.append(title, sub);
  brandGroup.append(brandMark, brandText);

  const pillsWrap = document.createElement("div");
  pillsWrap.className = "status-pills";

  function makePill(initialText) {
    const el = document.createElement("span");
    el.className = "pill";
    const dot = document.createElement("span");
    dot.className = "pill-dot";
    const label = document.createElement("span");
    label.textContent = initialText;
    el.append(dot, label);
    return { el, label };
  }

  const modePill = makePill("SHOW");
  const audioPill = makePill("Sound: --");
  const sdkPill = makePill("Lights: --");
  const fpsPill = makePill("-- fps");
  const wsPill = makePill("Link: --");
  pillsWrap.append(modePill.el, audioPill.el, sdkPill.el, fpsPill.el, wsPill.el);

  const controlsWrap = document.createElement("div");
  controlsWrap.className = "master-controls";

  // Master Brightness
  const brightBox = document.createElement("div");
  brightBox.className = "inline-slider";
  const brightLabel = document.createElement("label");
  brightLabel.htmlFor = "master-brightness-slider";
  brightLabel.textContent = "Master";
  const brightInput = document.createElement("input");
  brightInput.id = "master-brightness-slider";
  brightInput.type = "range";
  brightInput.min = "0";
  brightInput.max = "1";
  brightInput.step = "0.01";
  brightInput.value = "1";
  const brightVal = document.createElement("span");
  brightVal.className = "value-mono";
  brightVal.textContent = "100%";
  brightBox.append(brightLabel, brightInput, brightVal);

  // Gamma
  const gammaBox = document.createElement("div");
  gammaBox.className = "inline-slider";
  const gammaLabel = document.createElement("label");
  gammaLabel.htmlFor = "master-gamma-slider";
  gammaLabel.textContent = "Curve";
  gammaBox.title = "Dimmer curve (gamma). Higher = deeper, punchier darks.";
  const gammaInput = document.createElement("input");
  gammaInput.id = "master-gamma-slider";
  gammaInput.type = "range";
  gammaInput.min = "0.5";
  gammaInput.max = "4.0";
  gammaInput.step = "0.05";
  gammaInput.value = "2.2";
  const gammaVal = document.createElement("span");
  gammaVal.className = "value-mono";
  gammaVal.textContent = "2.20";
  gammaBox.append(gammaLabel, gammaInput, gammaVal);

  // Blackout
  const blackoutBtn = document.createElement("button");
  blackoutBtn.type = "button";
  blackoutBtn.className = "btn btn--danger";
  blackoutBtn.textContent = "Blackout";
  blackoutBtn.title = "Kill all lights instantly (key: B)";

  // Theme Drawer Toggle
  const themeBtn = document.createElement("button");
  themeBtn.type = "button";
  themeBtn.className = "btn";
  themeBtn.textContent = "Theme";
  themeBtn.title = "Colors and size of this page";

  // Big Start control: visible whenever the engine is paused in Mapper mode.
  const goLiveBtn = document.createElement("button");
  goLiveBtn.type = "button";
  goLiveBtn.className = "btn go-live-btn hidden";
  goLiveBtn.textContent = "▶ START";
  goLiveBtn.title = "Leave patch mode and start the light show";
  goLiveBtn.addEventListener("click", () => handlers.onGoLive());

  const liveIndicator = document.createElement("span");
  liveIndicator.className = "live-indicator hidden";
  liveIndicator.textContent = "SHOW LIVE";

  controlsWrap.append(goLiveBtn, liveIndicator, brightBox, gammaBox, blackoutBtn, themeBtn);
  container.append(brandGroup, pillsWrap, controlsWrap);

  let currentBlackout = false;
  let draggingBright = false;
  let draggingGamma = false;
  let brightTimer = null;
  let gammaTimer = null;

  brightInput.addEventListener("pointerdown", () => { draggingBright = true; });
  brightInput.addEventListener("pointerup", () => { draggingBright = false; });
  brightInput.addEventListener("input", () => {
    const val = parseFloat(brightInput.value);
    brightVal.textContent = `${Math.round(val * 100)}%`;
    clearTimeout(brightTimer);
    brightTimer = setTimeout(() => handlers.onMasterBrightness(val), 45);
  });
  brightInput.addEventListener("change", () => {
    draggingBright = false;
    handlers.onMasterBrightness(parseFloat(brightInput.value));
  });

  gammaInput.addEventListener("pointerdown", () => { draggingGamma = true; });
  gammaInput.addEventListener("pointerup", () => { draggingGamma = false; });
  gammaInput.addEventListener("input", () => {
    const val = parseFloat(gammaInput.value);
    gammaVal.textContent = val.toFixed(2);
    clearTimeout(gammaTimer);
    gammaTimer = setTimeout(() => handlers.onGamma(val), 45);
  });
  gammaInput.addEventListener("change", () => {
    draggingGamma = false;
    handlers.onGamma(parseFloat(gammaInput.value));
  });

  blackoutBtn.addEventListener("click", () => {
    handlers.onToggleBlackout(!currentBlackout);
  });

  themeBtn.addEventListener("click", () => {
    handlers.onToggleThemeDrawer();
  });

  function setPillVariant(pill, variant) {
    pill.el.className = variant ? `pill pill--${variant}` : "pill";
  }

  function updateWsStatus(status) {
    if (status === "connected") {
      setPillVariant(wsPill, "ok");
      wsPill.label.textContent = "Link: OK";
    } else {
      setPillVariant(wsPill, "warn");
      wsPill.label.textContent = "Link: reconnecting";
    }
  }

  function updateTelemetry(telemetry) {
    if (!telemetry) return;

    const isMapper = telemetry.mode === "mapper";
    setPillVariant(modePill, isMapper ? "accent" : "ok");
    modePill.label.textContent = isMapper ? "PATCH" : "SHOW";
    goLiveBtn.classList.toggle("hidden", !isMapper);
    liveIndicator.classList.toggle("hidden", isMapper);

    // PipeWire Audio Pill
    const audio = telemetry.audio || {};
    if (!audio.enabled) {
      setPillVariant(audioPill, "warn");
      audioPill.label.textContent = "Sound: off (sim)";
      audioPill.el.title = "Audio capture disabled (--no-audio)";
    } else if (audio.state === "running") {
      setPillVariant(audioPill, audio.is_silent ? "ok" : "ok");
      audioPill.label.textContent = audio.is_silent ? "Sound: quiet" : "Sound: playing";
      audioPill.el.title = `PipeWire monitor: ${audio.device || "@DEFAULT_MONITOR@"}`;
    } else if (audio.state === "reconnecting" || audio.state === "starting") {
      setPillVariant(audioPill, "warn");
      audioPill.label.textContent = `Sound: ${String(audio.state)}`;
      audioPill.el.title = audio.last_error || "Reconnecting to PipeWire monitor";
    } else {
      setPillVariant(audioPill, "error");
      audioPill.label.textContent = `Sound: ${String(audio.state || "off")}`;
      audioPill.el.title = audio.last_error || "Audio capture stopped";
    }

    // OpenRGB SDK Pill
    const sdk = telemetry.sdk || {};
    if (!sdk.enabled) {
      setPillVariant(sdkPill, "warn");
      sdkPill.label.textContent = "Lights: preview only";
      sdkPill.el.title = "OpenRGB SDK disabled (--no-sdk); local preview active";
    } else if (sdk.connected) {
      setPillVariant(sdkPill, "ok");
      sdkPill.label.textContent = "Lights: connected";
      sdkPill.el.title = `Connected to ${sdk.controller_name || "OpenRGB"} (${sdk.host}:${sdk.port})`;
    } else {
      setPillVariant(sdkPill, "warn");
      sdkPill.label.textContent = "Lights: offline";
      sdkPill.el.title = sdk.last_error || "OpenRGB SDK offline — preview active, auto-reconnecting";
    }

    // FPS Pill
    const measured = typeof telemetry.fps_measured === "number" ? telemetry.fps_measured.toFixed(0) : "0";
    const target = telemetry.fps_target || 60;
    fpsPill.label.textContent = isMapper ? "Paused" : `${measured}/${target} fps`;
    setPillVariant(fpsPill, isMapper ? "warn" : "");

    // Master Controls
    if (!draggingBright && typeof telemetry.master_brightness === "number") {
      brightInput.value = String(telemetry.master_brightness);
      brightVal.textContent = `${Math.round(telemetry.master_brightness * 100)}%`;
    }
    if (!draggingGamma && typeof telemetry.gamma === "number") {
      gammaInput.value = String(telemetry.gamma);
      gammaVal.textContent = telemetry.gamma.toFixed(2);
    }

    currentBlackout = Boolean(telemetry.blackout);
    if (currentBlackout) {
      blackoutBtn.className = "btn btn--blackout-active";
      blackoutBtn.textContent = "BLACKOUT ON (B)";
    } else {
      blackoutBtn.className = "btn btn--danger";
      blackoutBtn.textContent = "Blackout";
    }
  }

  return { updateTelemetry, updateWsStatus };
}
