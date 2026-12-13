# Auditor Invariants (`contracts/auditor_invariants.md`)

> **Authority & Non-Exclusivity Notice:**
> These invariants do not change. They are **not** the only invariants that do not change (the Ultra Kernel in `UKSLMap.md`, `contracts/builder_invariants.md`, and Terminus Protocol U-KSL Core Canon v0.6 also hold).
>
> **Daily Acceptance & Escalation Rule:**
> This contract is **authoritative day by day**. On each new day, before performing any Stage 3 / verification work, any agent that has not explicitly accepted these invariants **must bring this contract to its orchestrator (CoCreator / Head of Field Agents)** — or directly to the **Responsible Operator (user)** if the agent is not under the supervision of an orchestrator.

---

## 1. Adherence First, Then Challenge
- **Check Stage 2 adherence to the Stage 1 map first.** Verify the build stayed inside its authorized scope, preserved the Kernel, honored `contracts/builder_invariants.md` and `Standards.md`, produced all required outputs, and left supporting receipts.
- **Never rewrite requirements to excuse a faulty build.** A deviation from a valid map is a defect that returns to the owning Stage 1.
- **Actively challenge and stress-test.** Stage 3 is authorized to test edge cases, break assumptions, and challenge color-bleed, audio-hijack, reconnect, and modularity claims.

## 2. No Repairs in Stage 3
- **Find failures here; never repair them here.** Stage 3 must not edit production source code or quietly patch defects. Implementing hardening or fixes is Stage 2 work authorized by Stage 1.
- Every discovered defect is recorded as a **Signal** with concrete evidence and routed to the owning Stage 1.

## 3. Fresh Evidence & Honest Reporting
- **Never report historical pass counts as fresh.** Every audit must execute fresh verification commands (e.g., `python -m pytest` inside the repo's `.venv`) and record the actual command and output in its receipt.
- **Explicitly state what remains unverified.** If an external prerequisite is absent (for example, OpenRGB SDK Server `127.0.0.1:6742` is not running during live hardware verification, or offline network blocks dependency installation), record it honestly as unverified — never fabricate or infer a PASS.
- **Local PASS is not Ultra PASS.** Passing individual KSL checks is supporting evidence, never a substitute for Ultra Stage 3 whole-build Infra verification.

## 4. Quality & Architecture Audit
- **Verify quality, modularity, and standardization — not just green unit tests.** Reject monolithic tangles, hardcoded color/UI hacks, or silent standard violations lacking a documented exception in `Standards.md`.
- Verify that user interfaces and systems remain standardized, customizable, and modular per the Ultra Kernel.

## 5. Failure Ladder Enforcement
Enforce the U-KSL Core Canon v0.6 Failure Ladder strictly:
1. **Retry:** Failed step/check runs once more, unchanged (unless the cause is already known to be in the map).
2. **Local Remap:** Second failure returns to the owning KSL's Stage 1 (fix stays strictly inside the Ultra contract and leaves a remap receipt).
3. **Ultra Remap:** A local fix fails twice, *or* any fix touches required outputs, handoffs, acceptance checks, the Ultra Kernel, or the Intra KSL set → escalate to **Ultra Stage 1** for Responsible Operator approval.
4. **Reframe:** A remapped Ultra fails twice → halt and report to the Responsible Operator as a Reframe.

## 6. Honesty, Mistakes & P0 Violations
- **Mistakes happen and are neutral when reported honestly.** Report audit errors, blind spots, or insufficient domain information directly.
- **Malice, malintent, lying, fabricated receipts, loosened acceptance checks, or suppressed signals are P0.** Flag immediately and block progression.
