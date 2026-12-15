/**
 * Display vocabulary: maps engine identifiers to DJ / lighting-desk words.
 * Presentation only — API payloads, preset JSON and engine names are unchanged.
 */

export const FX_TYPE_LABELS = {
  audio_comet: "Chase",
  band_flash: "Flash",
  solid: "Wash",
  sparkle: "Sparkle",
};

export function fxTypeLabel(layerType, fallback) {
  return FX_TYPE_LABELS[layerType] || fallback || layerType;
}

// Per-parameter labels. Keyed by param name; `layerType:name` overrides when one
// name means different things on different FX.
const PARAM_LABELS = {
  base_speed: "Speed",
  direction: "Direction",
  comet_count: "Chasers",
  tail_length: "Tail",
  head_width: "Head size",
  spawn_on_hit: "Fire a chaser on each hit",
  max_spawned: "Max hit chasers",
  spawn_speed: "Hit chaser speed",
  spawn_revolutions: "Hit chaser laps",
  speed_kick: "Hit speed boost",
  speed_drag: "Boost falloff",
  tail_punch: "Tail punch",
  flip_on_hit: "Reverse on each hit",
  hold_ms: "Hold",
  decay_ms: "Release",
  decay_curve: "Release shape",
  trigger_level: "Level trigger",
  pattern: "Pattern",
  velocity_scale: "Harder hit = brighter",
  min_brightness: "Floor",
  audio_reactivity: "Pulse amount",
  density: "Density",
  min_level: "Shimmer threshold",
  seed: "Random seed",
  "sparkle:decay_ms": "Sparkle release",
};

export function paramLabel(layerType, schema) {
  return PARAM_LABELS[`${layerType}:${schema.name}`] || PARAM_LABELS[schema.name] || schema.label || schema.name;
}

// The controls each FX shows up front; the rest live under "More settings".
export const PRIMARY_PARAMS = {
  audio_comet: ["base_speed", "direction", "tail_length", "spawn_on_hit"],
  band_flash: ["hold_ms", "decay_ms", "pattern"],
  solid: ["audio_reactivity", "min_brightness"],
  sparkle: ["density", "decay_ms"],
};

export function isPrimaryParam(layerType, name) {
  return (PRIMARY_PARAMS[layerType] || []).includes(name);
}

const UNIT_LABELS = {
  "rev/s": "laps/s",
  revs: "laps",
  "1/s": "/s",
};

export function formatParam(schema, value) {
  if (value === null || value === undefined) return "auto";
  if (schema.unit === "fraction") return `${Math.round(Number(value) * 100)}%`;
  const unitText = UNIT_LABELS[schema.unit] ?? schema.unit;
  const unit = unitText ? ` ${unitText}` : "";
  if (schema.type === "float") {
    const step = schema.step || 0.01;
    const decimals = step >= 1 ? 0 : step >= 0.1 ? 1 : 2;
    return `${Number(value).toFixed(decimals)}${unit}`;
  }
  return `${value}${unit}`;
}

export function choiceLabel(schema, choice) {
  if (schema.name === "direction") {
    return choice === 1 ? "Clockwise" : "Counter-clockwise";
  }
  const text = String(choice).replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export const BLEND_LABELS = {
  replace: "Hard cut",
  fade_black: "Fade through black",
};

export function blendLabel(mode) {
  return BLEND_LABELS[mode] || mode;
}

// "halo2_fan_1" -> "Fan 1"
export function fixtureLabel(groupName) {
  const text = String(groupName || "").replace(/^halo2_/, "").replace(/_/g, " ").trim();
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : "Fan";
}
