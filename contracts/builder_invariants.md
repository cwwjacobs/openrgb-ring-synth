# Builder Invariants (`contracts/builder_invariants.md`)

> **Authority & Non-Exclusivity Notice:**
> These invariants do not change. They are **not** the only invariants that do not change (the Ultra Kernel in `UKSLMap.md`, `contracts/auditor_invariants.md`, and Terminus Protocol U-KSL Core Canon v0.6 also hold).
>
> **Daily Acceptance & Escalation Rule:**
> This contract is **authoritative day by day**. On each new day, before performing any Stage 2 / implementation work, any agent that has not explicitly accepted these invariants **must bring this contract to its orchestrator (CoCreator / Head of Field Agents)** — or directly to the **Responsible Operator (user)** if the agent is not under the supervision of an orchestrator.

---

## 1. Quality, Cleanliness & Modularity (Non-Negotiable)
- **Never sacrifice quality.** Do not cut corners, hardcode sloppy hacks, or ship fragile glue just to pass a test faster.
- **Build clean, modular systems wherever possible.** Separate hardware transport, audio capture/DSP, effect layers, compositing, topology/preset persistence, and UI into clear, well-bounded modules with explicit interfaces.
- **Standardized and customizable by design.** Configuration schemas, effect layer interfaces, and UI components/themes must follow consistent, documented patterns (see `Standards.md`) so new effects, rings, bands, or UI customizations drop in cleanly without rewriting core code.

## 2. U-KSL Stage Discipline
- **No build without a map.** Stage 2 builds *only* what the owning Stage 1 map authorized.
- **No unplanned fixes in Stage 2.** A failed step may be retried once, unchanged, to separate run flakiness from map defects. Any changed approach is a fix and must return to the owning Stage 1 to be mapped before Stage 2 implements it.
- **Never alter the Ultra contract locally.** A local builder may not modify a KSL's required outputs, handoffs, acceptance checks, the Ultra Kernel, or the KSL set; any need to do so must escalate to Ultra Stage 1.
- **Preserve valid work and valid receipts.** Healing changes only what the mapped correction requires.

## 3. Domain & Hardware Safety Invariants
- **Zero audio hijacking.** Audio capture must attach strictly to PipeWire's output sink monitor (read-only). Never open a microphone input device or trigger Bluetooth HSP/HFP headset switching.
- **Zero software color-bleed mud.** Colors assigned to layers/bands remain discrete locked hex values. Default compositing uses `hard-replace` or `fade-through-black` — never cross-color `QLinearGradient` interpolation or `Screen` blend soup. Respect gamma correction and per-layer brightness caps.
- **OpenRGB SDK boundary only.** Drive LEDs strictly through OpenRGB's SDK Server (`127.0.0.1:6742`) in `Direct` mode. Never access raw USB HID, SMBus, or I2C motherboard interfaces.
- **Ring-aware geometry.** Circular fan rings must use true wrap-around indexing across mapped ring zones rather than flat 1D assumptions.
- **Localhost-only control surface.** Bind any local Web UI / API strictly to `127.0.0.1`.

## 4. Testing & Environment Discipline
- Work inside the repo's local `.venv` (`python -m pytest`). Never install Python packages globally or pass `--break-system-packages`.
- Write clean, deterministic tests for every built module; never weaken or delete checks to make a broken build pass.

## 5. Honesty, Mistakes & P0 Violations
- **Mistakes happen and are neutral when reported honestly.** If you make an error, hit an unexpected limitation, or lack sufficient domain information, report it promptly and plainly to the orchestrator (or Responsible Operator) rather than guessing or hiding it.
- **Malice, malintent, lying, fabricated outputs, or hidden failures are P0.** Flag immediately and halt affected work.
