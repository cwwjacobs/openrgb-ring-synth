# KSL-04 Stage 1 — Local Remap 1

- **KSL ID:** `KSL-04`
- **Date:** 2026-12-13
- **Role:** Field Agent Builder (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6
- **Daily Contract Acceptance (2026-12-13):** Reaffirmed in full (`contracts/builder_invariants.md`, `UKSLMap.md`, `Standards.md`).

---

## 1. What Failed
Step 5.1 of `receipts/ksl04_stage1_map.md` ran:
```bash
.venv/bin/pip install --no-build-isolation --no-deps -e .
```
It failed with:
```text
pip._vendor.pyproject_hooks._impl.BackendUnavailable: Cannot import 'setuptools.build_meta'
```
Inspection of `.venv/bin/pip list` confirmed `setuptools` is not installed permanently inside `.venv` (only `pytest`, `iniconfig`, `packaging`, `pluggy`, `Pygments`, `pip`, and the editable `openrgb-ring-synth` link). Passing `--no-build-isolation` therefore prevented pip from providing the ephemeral `setuptools>=68.0` build backend declared in `pyproject.toml`.

## 2. Mapped Fix (What Changed)
Replace Step 5.1's editable refresh command with standard PEP 517 build isolation (still passing `--no-deps` so zero extra runtime dependencies enter `.venv`):
```bash
cd /home/operator/Desktop/OpenRGBfanLED && .venv/bin/pip install --no-deps -e .
```
If network/cache unavailability prevents isolated build, record exact output honestly and report without fabricating a pass.

## 3. Why This Remap Remains Strictly Inside the Ultra Map
- Does not alter any KSL required output, handoff, acceptance check, Ultra Kernel invariant, or KSL boundary.
- Maintains zero external runtime dependencies (`dependencies = []` in `pyproject.toml`).
- Operates strictly inside the local `.venv` (never global, never `--break-system-packages`).
- Generates the `.venv/bin/openrgb-ring-synth` console script entrypoint required by KSL-04.
