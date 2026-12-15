/**
 * Live <canvas> Circular Fan Ring Preview component.
 * Renders concentric inner/outer Halo² rings grouped by RingZone.group (and linear strips
 * when is_ring=false) directly from pre-gamma `preview_colors`.
 * Works smoothly even when OpenRGB SDK is offline, and supports click-to-probe in Mapper mode.
 */

import { fixtureLabel } from "./vocab.js";

function logicalOrder(ring) {
  const indices = ring.led_indices || [];
  const n = indices.length;
  if (n === 0) return [];
  if (ring.is_ring) {
    const offset = ((ring.start_offset || 0) % n + n) % n;
    const step = ring.reverse ? -1 : 1;
    const ordered = [];
    for (let k = 0; k < n; k += 1) {
      ordered.push(indices[((offset + step * k) % n + n) % n]);
    }
    return ordered;
  }
  return ring.reverse ? [...indices].reverse() : [...indices];
}

function hexToRgba(hex, alpha) {
  if (!hex || hex.length !== 7) return `rgba(0, 0, 0, ${alpha})`;
  const r = parseInt(hex.slice(1, 3), 16);
  const g = parseInt(hex.slice(3, 5), 16);
  const b = parseInt(hex.slice(5, 7), 16);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

export function createRingPreview(container, handlers) {
  container.textContent = "";

  const canvasWrap = document.createElement("div");
  canvasWrap.className = "ring-canvas-wrap";

  const canvas = document.createElement("canvas");
  canvas.className = "ring-canvas";
  canvasWrap.append(canvas);

  const legend = document.createElement("div");
  legend.className = "ring-preview-legend";
  const legendLeft = document.createElement("span");
  legendLeft.textContent = "";
  const legendRight = document.createElement("span");
  legendRight.className = "value-mono";
  legendRight.textContent = "";
  legend.append(legendLeft, legendRight);

  container.append(canvasWrap, legend);

  const ctx = canvas.getContext("2d");
  let topology = null;
  let telemetry = null;
  let hitTargets = [];

  function syncCanvasSize() {
    const rect = canvas.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const width = Math.max(280, Math.round(rect.width || 400));
    const height = Math.max(240, Math.round(rect.height || 310));
    if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { width, height };
  }

  function groupZones(topo) {
    const groups = new Map();
    const rings = (topo && topo.rings) || [];
    for (const ring of rings) {
      const key = ring.group || ring.id;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(ring);
    }
    return Array.from(groups.entries()).map(([groupName, groupRings]) => ({
      groupName,
      rings: [...groupRings].sort((a, b) => a.led_indices.length - b.led_indices.length),
    }));
  }

  function draw() {
    const { width, height } = syncCanvasSize();
    ctx.clearRect(0, 0, width, height);
    hitTargets = [];

    if (!topology) return;

    const colors = (telemetry && telemetry.preview_colors) || [];
    const isMapper = Boolean(telemetry && telemetry.mode === "mapper");
    const highlighted = new Set(
      (telemetry && telemetry.mapper && telemetry.mapper.highlighted_indices) || []
    );

    const groups = groupZones(topology);
    if (groups.length === 0) {
      ctx.fillStyle = "#6c7f9c";
      ctx.font = "16px system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("No fans set up yet — add them under Patch", width / 2, height / 2);
      return;
    }

    const cols = Math.min(groups.length, groups.length <= 2 ? groups.length : 3);
    const rows = Math.ceil(groups.length / cols);
    const cellW = width / cols;
    const cellH = height / rows;

    groups.forEach((group, gIdx) => {
      const col = gIdx % cols;
      const row = Math.floor(gIdx / cols);
      const cx = cellW * (col + 0.5);
      const cy = cellH * (row + 0.5) - 6;
      const maxRadius = Math.min(cellW, cellH) * 0.40;

      const circularRings = group.rings.filter((r) => r.is_ring);
      const linearStrips = group.rings.filter((r) => !r.is_ring);

      // Fan housing silhouette
      if (circularRings.length > 0) {
        ctx.save();
        ctx.beginPath();
        ctx.arc(cx, cy, maxRadius + 10, 0, Math.PI * 2);
        ctx.fillStyle = "rgba(18, 26, 40, 0.72)";
        ctx.fill();
        ctx.lineWidth = 1.5;
        ctx.strokeStyle = "rgba(148, 179, 224, 0.16)";
        ctx.stroke();

        // Center hub cap
        ctx.beginPath();
        ctx.arc(cx, cy, maxRadius * 0.24, 0, Math.PI * 2);
        ctx.fillStyle = "#0b101a";
        ctx.fill();
        ctx.strokeStyle = "rgba(148, 179, 224, 0.18)";
        ctx.stroke();
        ctx.restore();

        const ringCount = circularRings.length;
        circularRings.forEach((ring, rIdx) => {
          const frac = ringCount === 1
            ? 0.80
            : 0.44 + (0.48 * rIdx) / Math.max(1, ringCount - 1);
          const radius = maxRadius * frac;
          const ordered = logicalOrder(ring);
          const n = ordered.length;

          // Subtle ring guide track
          ctx.beginPath();
          ctx.arc(cx, cy, radius, 0, Math.PI * 2);
          ctx.strokeStyle = "rgba(148, 179, 224, 0.10)";
          ctx.lineWidth = Math.max(4, Math.min(10, maxRadius * 0.12));
          ctx.stroke();

          const dotR = Math.max(4.5, Math.min(8.5, (2 * Math.PI * radius) / Math.max(n * 3.1, 12)));

          for (let k = 0; k < n; k += 1) {
            const ledIdx = ordered[k];
            const angle = (k / n) * Math.PI * 2 - Math.PI / 2;
            const x = cx + Math.cos(angle) * radius;
            const y = cy + Math.sin(angle) * radius;
            const hex = colors[ledIdx] || "#000000";
            const isLit = hex !== "#000000";
            const isProbed = isMapper && highlighted.has(ledIdx);

            if (isLit) {
              const glow = ctx.createRadialGradient(x, y, dotR * 0.2, x, y, dotR * 2.5);
              glow.addColorStop(0, hexToRgba(hex, 0.85));
              glow.addColorStop(0.45, hexToRgba(hex, 0.28));
              glow.addColorStop(1, hexToRgba(hex, 0.0));
              ctx.beginPath();
              ctx.arc(x, y, dotR * 2.5, 0, Math.PI * 2);
              ctx.fillStyle = glow;
              ctx.fill();
            }

            ctx.beginPath();
            ctx.arc(x, y, dotR, 0, Math.PI * 2);
            ctx.fillStyle = isLit ? hex : "#161f2f";
            ctx.fill();
            ctx.lineWidth = isProbed ? 2.2 : 1;
            ctx.strokeStyle = isProbed
              ? "#ffffff"
              : isLit
                ? "rgba(255,255,255,0.45)"
                : "rgba(148,179,224,0.22)";
            ctx.stroke();

            if (isMapper) {
              ctx.fillStyle = isProbed ? "#04080f" : "#9db1cc";
              ctx.font = "bold 11px ui-monospace, monospace";
              ctx.textAlign = "center";
              ctx.textBaseline = "middle";
              ctx.fillText(String(ledIdx), x, y + 0.5);
            }

            hitTargets.push({ ledIdx, x, y, r: Math.max(dotR + 4, 11) });
          }
        });
      }

      // Linear strips (is_ring === false)
      linearStrips.forEach((strip, sIdx) => {
        const ordered = logicalOrder(strip);
        const n = ordered.length;
        const barW = cellW * 0.82;
        const x0 = cx - barW / 2;
        const y0 = circularRings.length > 0
          ? cy + maxRadius + 20 + sIdx * 20
          : cy - ((linearStrips.length - 1) * 14) + sIdx * 28;
        const step = n > 1 ? barW / (n - 1) : 0;
        const dotR = Math.max(4, Math.min(7, barW / Math.max(n * 3, 12)));

        for (let k = 0; k < n; k += 1) {
          const ledIdx = ordered[k];
          const x = n > 1 ? x0 + k * step : cx;
          const y = y0;
          const hex = colors[ledIdx] || "#000000";
          const isLit = hex !== "#000000";
          const isProbed = isMapper && highlighted.has(ledIdx);

          ctx.beginPath();
          ctx.arc(x, y, dotR, 0, Math.PI * 2);
          ctx.fillStyle = isLit ? hex : "#161f2f";
          ctx.fill();
          ctx.lineWidth = isProbed ? 2 : 1;
          ctx.strokeStyle = isProbed ? "#ffffff" : "rgba(148,179,224,0.28)";
          ctx.stroke();

          hitTargets.push({ ledIdx, x, y, r: Math.max(dotR + 4, 11) });
        }
      });

      // Group label
      ctx.fillStyle = "#8ea3c2";
      ctx.font = "14px system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "bottom";
      ctx.fillText(fixtureLabel(group.groupName), cx, cellH * (row + 1) - 4);
    });

    legendRight.textContent = isMapper
      ? "Patch mode: click any LED to light it"
      : `${new Set(topology.rings.map((r) => r.group)).size} fans · ${topology.rings.length} rings`;
  }

  canvas.addEventListener("click", (ev) => {
    if (!telemetry || telemetry.mode !== "mapper") return;
    const rect = canvas.getBoundingClientRect();
    const x = ev.clientX - rect.left;
    const y = ev.clientY - rect.top;
    let best = null;
    let bestDist = Infinity;
    for (const target of hitTargets) {
      const d = Math.hypot(x - target.x, y - target.y);
      if (d <= target.r && d < bestDist) {
        best = target;
        bestDist = d;
      }
    }
    if (best && handlers.onProbeLed) {
      handlers.onProbeLed(best.ledIdx);
    }
  });

  window.addEventListener("resize", () => draw());

  return {
    setTopology(nextTopology) {
      topology = nextTopology;
      draw();
    },
    updateTelemetry(nextTelemetry) {
      telemetry = nextTelemetry;
      draw();
    },
  };
}
