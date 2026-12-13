# Claude / Agent Instructions — openrgb-ring-synth

## Governing Documents (Read First)
Before doing any work in this repository, read and respect:
1. `UKSLMap.md` — Governing Terminus Protocol U-KSL v0.6 Ultra Map.
2. `contracts/builder_invariants.md` — Authoritative Stage 2 / Builder invariants (daily acceptance required).
3. `contracts/auditor_invariants.md` — Authoritative Stage 3 / Auditor invariants (daily acceptance required).
4. `Standards.md` — Code, DSP, compositor, UI standards, and hardware caveats/exceptions.

**Daily Contract Rule:** `contracts/builder_invariants.md` and `contracts/auditor_invariants.md` are authoritative day by day. On each new day, if an agent has not explicitly accepted its applicable contract, it must bring it to its orchestrator (CoCreator / Head of Field Agents), or directly to the Responsible Operator (user) if unsupervised, before proceeding.

## Testing

Before running tests, set up a local environment in the repo:

    python3 -m venv .venv
    . .venv/bin/activate
    pip install -e '.[test]' || pip install pytest

Run tests with `python -m pytest`. Never install packages globally or use
--break-system-packages. If pytest cannot be installed (no network), record
the exact failed command and its output, run what can be run directly, and
label the full suite as unrun. Do not report historical pass counts as fresh.
