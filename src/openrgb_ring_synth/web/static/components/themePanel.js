/**
 * Theme & Customization Panel component:
 * 3 built-in themes (Obsidian Ice, Midnight Crimson, Phosphor Studio),
 * custom accent color override, and comfortable/compact density persisted in localStorage.
 */

const STORAGE_KEY = "openrgb_ring_synth.ui_prefs";

const THEMES = [
  { id: "obsidian-ice", label: "Obsidian Ice", defaultAccent: "#38a6ff" },
  { id: "midnight-crimson", label: "Midnight Crimson", defaultAccent: "#ff2a4f" },
  { id: "phosphor-studio", label: "Phosphor Studio", defaultAccent: "#2ee58a" },
];

function loadPrefs() {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return { theme: "obsidian-ice", density: "comfortable", accent: null };
    const parsed = JSON.parse(raw);
    return {
      theme: THEMES.some((t) => t.id === parsed.theme) ? parsed.theme : "obsidian-ice",
      density: parsed.density === "compact" ? "compact" : "comfortable",
      accent: typeof parsed.accent === "string" && /^#[0-9a-fA-F]{6}$/.test(parsed.accent)
        ? parsed.accent
        : null,
    };
  } catch {
    return { theme: "obsidian-ice", density: "comfortable", accent: null };
  }
}

function savePrefs(prefs) {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs));
  } catch {
    // Ignore storage quota / privacy mode errors.
  }
}

function applyPrefs(prefs) {
  const root = document.documentElement;
  root.setAttribute("data-theme", prefs.theme);
  root.setAttribute("data-density", prefs.density);
  if (prefs.accent) {
    root.style.setProperty("--accent-primary", prefs.accent);
    root.style.setProperty("--accent-glow", `${prefs.accent}42`);
  } else {
    root.style.removeProperty("--accent-primary");
    root.style.removeProperty("--accent-glow");
  }
}

export function createThemePanel(container) {
  const prefs = loadPrefs();
  applyPrefs(prefs);

  function render() {
    container.textContent = "";
    const grid = document.createElement("div");
    grid.className = "theme-drawer-grid";

    // Theme selector group
    const themeGroup = document.createElement("div");
    themeGroup.className = "theme-group";
    const themeLabel = document.createElement("span");
    themeLabel.className = "theme-group-label";
    themeLabel.textContent = "Theme";
    themeGroup.append(themeLabel);

    for (const theme of THEMES) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = prefs.theme === theme.id ? "btn btn--sm btn--chip-active" : "btn btn--sm";
      btn.textContent = theme.label;
      btn.addEventListener("click", () => {
        prefs.theme = theme.id;
        prefs.accent = null;
        applyPrefs(prefs);
        savePrefs(prefs);
        render();
      });
      themeGroup.append(btn);
    }

    // Accent override group
    const accentGroup = document.createElement("div");
    accentGroup.className = "theme-group";
    const accentLabel = document.createElement("span");
    accentLabel.className = "theme-group-label";
    accentLabel.textContent = "Accent";
    const activeTheme = THEMES.find((t) => t.id === prefs.theme) || THEMES[0];
    const colorInput = document.createElement("input");
    colorInput.type = "color";
    colorInput.value = prefs.accent || activeTheme.defaultAccent;
    colorInput.title = "Pick custom accent color";
    colorInput.addEventListener("input", () => {
      prefs.accent = colorInput.value;
      applyPrefs(prefs);
      savePrefs(prefs);
    });

    const resetBtn = document.createElement("button");
    resetBtn.type = "button";
    resetBtn.className = "btn btn--sm";
    resetBtn.textContent = "Reset Accent";
    resetBtn.addEventListener("click", () => {
      prefs.accent = null;
      applyPrefs(prefs);
      savePrefs(prefs);
      render();
    });
    accentGroup.append(accentLabel, colorInput, resetBtn);

    // Density group
    const densityGroup = document.createElement("div");
    densityGroup.className = "theme-group";
    const densityLabel = document.createElement("span");
    densityLabel.className = "theme-group-label";
    densityLabel.textContent = "Density";

    for (const mode of ["comfortable", "compact"]) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = prefs.density === mode ? "btn btn--sm btn--chip-active" : "btn btn--sm";
      btn.textContent = mode === "comfortable" ? "Comfortable" : "Compact";
      btn.addEventListener("click", () => {
        prefs.density = mode;
        applyPrefs(prefs);
        savePrefs(prefs);
        render();
      });
      densityGroup.append(btn);
    }

    // Close button
    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "btn btn--sm";
    closeBtn.textContent = "Close";
    closeBtn.addEventListener("click", () => container.classList.add("hidden"));

    grid.append(themeGroup, accentGroup, densityGroup, closeBtn);
    container.append(grid);
  }

  render();

  return {
    toggle: () => container.classList.toggle("hidden"),
  };
}
