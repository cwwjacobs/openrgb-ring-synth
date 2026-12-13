# KSL-02 Stage 3 — Re-Audit Receipt (Local Remap 2)

- **KSL ID:** `KSL-02` — PipeWire 48 kHz Monitor Audio & Multi-Band Onset Engine
- **Date:** 2026-12-13
- **Role:** Field Agent Auditor (under CoCreator / Orchestrator Gem)
- **Methodology:** Terminus Protocol — U-KSL Core Canon v0.6
- **Audited Receipts:** `receipts/ksl02_stage1_remap2.md`, `receipts/ksl02_stage2_remap2_build.md`
- **Prior Receipts Verified Preserved:** `receipts/ksl02_stage1_map.md`, `receipts/ksl02_stage1_remap1.md`, `receipts/ksl02_stage2_build.md`, `receipts/ksl02_stage3_audit.md`
- **Governing Documents Read:** `UKSLMap.md`, `contracts/auditor_invariants.md`, `contracts/builder_invariants.md`, `Standards.md`, `src/openrgb_ring_synth/models.py`, `pyproject.toml`
- **Verdict:** **PASS** *(Local KSL-02 PASS; not a substitute for Ultra Stage 3)*

---

## 1. Daily Contract Acceptance (2026-12-13)

I explicitly accept **`contracts/auditor_invariants.md`** in full for **2026-12-13**, together with the Ultra Kernel in `UKSLMap.md`, `contracts/builder_invariants.md`, `Standards.md`, and Terminus Protocol U-KSL Core Canon v0.6. I verified Stage 2 Remap #2 adherence to `receipts/ksl02_stage1_remap2.md` first, confirmed all earlier receipts and out-of-scope files were preserved untouched, executed fresh verification and adversarial challenge commands inside `.venv`, made **zero edits** to production source code, configs, or tests (writing only this audit receipt), and report all findings and unverified boundaries honestly.

---

## 2. Stage 2 Remap #2 Adherence Check (First Gate)

| Check Area | Governing Source | Result | Evidence |
| --- | --- | --- | --- |
| Preservation of Earlier Receipts | `builder_invariants.md` §2, `receipts/ksl02_stage1_remap2.md` §4 | **PASS** | `stat` confirms identical timestamps and byte sizes on `ksl02_stage1_map.md` (`14:31:55`, `10655 B`), `ksl02_stage1_remap1.md` (`14:36:50`, `4582 B`), `ksl02_stage2_build.md` (`14:38:35`, `17482 B`), and `ksl02_stage3_audit.md` (`14:44:06`, `26052 B`). |
| Stage 1 → Stage 2 Discipline & Remap Scope | `receipts/ksl02_stage1_remap2.md`, `builder_invariants.md` §2 | **PASS** | `ksl02_stage1_remap2.md` (`14:45:45`) was written *before* code/test edits (`dsp.py` `14:46:41`, `capture.py` `14:47:19`, `__init__.py` `14:47:27`, `test_audio_dsp.py` `14:47:44`, `test_audio_capture.py` `14:48:01`). Every mapped change implemented faithfully; zero unplanned deviations. |
| Authorized KSL-02 File Boundary & Ultra Map Compliance | `UKSLMap.md` §3 & §5, `ksl02_stage1_remap2.md` §4 | **PASS** | `git diff --stat` is empty. `pyproject.toml`, `UKSLMap.md`, `Standards.md`, `contracts/*.md`, `src/openrgb_ring_synth/__init__.py`, `models.py`, `sdk/*.py`, and `topology/*.py` are completely untouched. Zero changes to required outputs, handoffs, acceptance checks, Ultra Kernel, or KSL set. |
| Zero External Runtime Dependencies & Isolated Imports | `pyproject.toml`, `Standards.md` §1 | **PASS** | AST import audit across `src/openrgb_ring_synth/audio/{__init__,capture,dsp}.py` confirms `external=[]` (stdlib + `openrgb_ring_synth` only). Isolated subprocess imports of all 3 modules exit `rc=0`, empty stdout/stderr, `threading.active_count() == 1`. |
| Signal S1A & S1B Resolution (Extreme Amplitude Clamping, AGC Cap & Overflow Safety) | `receipts/ksl02_stage3_audit.md` §5, `ksl02_stage1_remap2.md` §3 | **PASS** | `DEFAULT_MAX_SAMPLE_AMPLITUDE = 16.0` (`+24 dBFS` headroom) and `DEFAULT_AGC_MAX_REFERENCE = 1.0` applied in `dsp.py` and `capture.py` with full config validation (`(0, 1e6]` and `>= agc_min_reference`). Clean `120 Hz` audio recovers `kick.level = 0.5262` at `0.10 s` and `0.6920` at `0.90 s` (and crisp onset recovery `< 1.0 s`) after `±1e20` / `±3.4e38` glitch hops. Zero crashes on `1e155`, `±1e200`, `1e308` at active Hann center or `band.gain = 1e308`. |
| Signal S2 Resolution (Printable Token, Input-Prefix & `executable` Hardening) | `receipts/ksl02_stage3_audit.md` §5, `ksl02_stage1_remap2.md` §3 | **PASS** | All 17 forbidden devices (including `foo\x7f.monitor`, `foo\x85.monitor`, `foo\x9b.monitor`, `alsa_input.*.monitor`, `bluez_input.*.monitor`, `ALSA_INPUT.*.monitor`, `input.mic.monitor`) and all 13 invalid `executable` tokens rejected across `validate_monitor_device`, `build_parec_command`, and `CaptureConfig`. |
| Quality, Modularity, Performance & Clean Restart Hygiene | `UKSLMap.md` Kernel #1, `Standards.md` §1–§2 | **PASS** | Fast path unchanged (`RealFFT(2048)` median `1.449 ms`, `MultiBandAnalyzer.analyze()` median `1.694 ms`, well under `5 ms`). `PipeWireMonitorCapture.start()` resets `_residual`, `_ring`, `_pending_samples`, and analyzer state cleanly on restart. |

---

## 3. Fresh Verification Command Outputs

### 3.1 Fresh `pytest` Suite (`.venv`)
**Exact Command:**
```bash
cd /home/operator/Desktop/OpenRGBfanLED && .venv/bin/python -m pytest -v tests/test_audio_dsp.py tests/test_audio_capture.py
```

**Observed Summary (Exit Code `0`, Fresh Run):**
```text
platform linux -- Python 3.14.8, pytest-9.2.0, pluggy-1.7.0 -- /home/operator/Desktop/OpenRGBfanLED/.venv/bin/python
rootdir: /home/operator/Desktop/OpenRGBfanLED
configfile: pyproject.toml
collected 76 items
... (all 76 tests in tests/test_audio_dsp.py and tests/test_audio_capture.py PASSED) ...
============================== 76 passed in 1.20s ==============================
```
*(33 tests in `tests/test_audio_dsp.py` + 43 tests in `tests/test_audio_capture.py`, up from 51 prior to Remap #2, with 25 new deterministic regression tests covering S1A, S1B, S2, and restart hygiene.)*

### 3.2 Exact Adversarial Re-Probes (S1A, S1B, S2, Config Bounds, AST Imports & Timing)
**Observed Output (Exit Code `0`, Verbatim):**
```text
=== 1. AST IMPORT & ISOLATION CHECK ===
  src/openrgb_ring_synth/audio/__init__.py: external=[]
  src/openrgb_ring_synth/audio/capture.py: external=[]
  src/openrgb_ring_synth/audio/dsp.py: external=[]
  Isolated imports: ALL PASS (rc=0, threads=1)

=== 2. SIGNAL S1A: 1e20 & 3.4e38 GLITCH -> RECOVERY CHECK (WITH & WITHOUT SILENCE GAP) ===
  S1A no-gap (+1.0e+20): {0.1: (0.5262, 0.4949), 0.5: (0.5897, 0.4949), 0.9: (0.692, 0.4949)}
  S1A no-gap (-1.0e+20): {0.1: (0.5262, 0.4949), 0.5: (0.5897, 0.4949), 0.9: (0.692, 0.4949)}
  S1A no-gap (+3.4e+38): {0.1: (0.5262, 0.4949), 0.5: (0.5897, 0.4949), 0.9: (0.692, 0.4949)}
  S1A no-gap (-3.4e+38): {0.1: (0.5262, 0.4949), 0.5: (0.5897, 0.4949), 0.9: (0.692, 0.4949)}
  S1A onset recovery after brief quiet: ALL PASS

=== 3. SIGNAL S1B: 1e155 / 1e200 / -1e200 / 1e308 OVERFLOW & EXTREME GAIN ===
  S1B center=+1.0e+20: OK rms=0.3536 peak=1.0000 kick_raw=0.0361 kick_lvl=0.4063
  S1B center=+3.4e+38: OK rms=0.3536 peak=1.0000 kick_raw=0.0361 kick_lvl=0.4376
  S1B center=+1.0e+155: OK rms=0.3536 peak=1.0000 kick_raw=0.0361 kick_lvl=0.4400
  S1B center=+1.0e+200: OK rms=0.3536 peak=1.0000 kick_raw=0.0361 kick_lvl=0.4402
  S1B center=-1.0e+200: OK rms=0.3536 peak=1.0000 kick_raw=0.0361 kick_lvl=0.4402
  S1B center=+1.0e+308: OK rms=0.3536 peak=1.0000 kick_raw=0.0361 kick_lvl=0.4402
  S1B huge gain=1e308: OK raw_energy=5.656267881339655e+307 level=0.9125

=== 4. SIGNAL S2: CONTROL CHARS, INPUT-PREFIX MONITORS & BAD EXECUTABLES ===
  All 17 forbidden devices REJECTED across validate/cmd/cfg
  All 13 bad executable tokens REJECTED across cmd/cfg
  All new parameter boundary checks REJECTED invalid inputs

=== 5. POST-REMAP DSP TIMING SANITY CHECK ===
  RealFFT(2048).magnitudes: median=1.449ms p95=1.465ms
  MultiBandAnalyzer(2048).analyze: median=1.694ms p95=1.710ms
ALL ADVERSARIAL PROBES PASSED!
```

### 3.3 Fresh Live PipeWire ~1.25 s Smoke Check & Process Teardown
**Observed Output (Exit Code `0`, Verbatim):**
```text
Command: ('parec', '--raw', '--format=float32le', '--rate=48000', '--channels=2', '--device=@DEFAULT_MONITOR@', '--latency-msec=15', '--client-name=openrgb-ring-synth', '--stream-name=sink-monitor')
Cards before: ['Name: alsa_card.pci-0000_01_00.1', 'Active Profile: output:hdmi-stereo', 'Name: alsa_card.pci-0000_0c_00.1', 'Active Profile: off', 'Name: alsa_card.pci-0000_0c_00.6', 'Active Profile: output:iec958-stereo+input:analog-stereo']
Sources during:
60	alsa_output.pci-0000_01_00.1.hdmi-stereo.monitor	PipeWire	s32le 2ch 48000Hz	SUSPENDED
61	alsa_output.pci-0000_0c_00.6.iec958-stereo.monitor	PipeWire	s32le 2ch 48000Hz	IDLE
62	alsa_input.pci-0000_0c_00.6.analog-stereo	PipeWire	s32le 2ch 48000Hz	SUSPENDED
Matching source-outputs during capture:
  Source Output #78
  Source: 61
  Sample Specification: float32le 2ch 48000Hz
  application.name = "openrgb-ring-synth"
  media.name = "sink-monitor"
  node.latency = "720/48000"
  target.object = "alsa_output.pci-0000_0c_00.6.iec958-stereo"
  stream.capture.sink = "true"
Cards unchanged during/after: True True
Live stats: CaptureStats(state=<CaptureState.RUNNING: 'running'>, device='@DEFAULT_MONITOR@', frames_processed=101, reconnect_count=0, last_error=None, is_running=True)
After stop stats: CaptureStats(state=<CaptureState.STOPPED: 'stopped'>, device='@DEFAULT_MONITOR@', frames_processed=101, reconnect_count=0, last_error=None, is_running=False)
PAREC_PACAT:NONE
```

---

## 4. Non-Blocking Informational Observation

- **Lock Ordering Hygiene (`capture.py:583-590` vs `663-713`):** `PipeWireMonitorCapture.start()` acquires `self._pipeline_lock` while holding `self._lock`, whereas `feed_pcm_bytes()` calls `_publish_frame()` (which acquires `self._lock`) while holding `self._pipeline_lock`. Because `start()` only enters that block when no background reader thread is alive, normal lifecycle operation (`start()` → background reader calls `feed_pcm_bytes()` → `stop()`) never contends. As future polish, publishing emitted frames after releasing `self._pipeline_lock` in `feed_pcm_bytes()` (matching `_emit_idle_silence_hop()`) would make lock ordering strictly canonical even if an external thread ever raced manual `feed_pcm_bytes()` directly against `start()` on a stopped instance.

---

## 5. Explicit Unverified Boundaries

- **Live Bluetooth Headset A2DP Retention:** **Unverified live on hardware during this audit** — no `bluez_card.*` Bluetooth headset was connected on the host (`pactl list cards` listed only the 3 PCI ALSA cards). Live `pactl list source-outputs` confirmed `stream.capture.sink = "true"` bound strictly to output monitor source `61` while mic source `62` stayed `SUSPENDED` and all card profiles remained unchanged. Re-verify live A2DP retention when the `soundcore Q20i` headset is connected in Ultra Stage 3.
- **Live Non-Silent PipeWire Audio Playback:** The host output sink was silent during the ~1.25 s live smoke check (`frames_processed=101`); full-spectrum tonal isolation (`45 Hz`–`16 kHz`) and onset detection were verified deterministically offline.
- **Downstream Subsystems & Live OpenRGB Hardware:** `KSL-03`, `KSL-04`, Ultra Stage 3 whole-build Infra checks, and live OpenRGB SDK Server (`127.0.0.1:6742`) LED output remain outside KSL-02 scope and unverified here.

---

## 6. Final Verdict

**PASS** — Both blocking Signal **S1 (S1A & S1B)** and bundled hardening Signal **S2** from `receipts/ksl02_stage3_audit.md` are cleanly, modularly, and completely resolved within `receipts/ksl02_stage1_remap2.md` and `UKSLMap.md`. All earlier receipts and out-of-scope files remain untouched, all `76/76` fresh pytest checks pass (`1.20 s`), every adversarial re-probe passes, 2048-point DSP timing remains well below `5 ms` (`1.449 ms` FFT / `1.694 ms` full analyze), and live PipeWire monitor capture verified `stream.capture.sink = "true"`, untouched microphone, unchanged card profiles, and zero leaked child processes (`PAREC_PACAT:NONE`).

*(Local KSL-02 PASS; whole-build Infra verification remains reserved for Ultra Stage 3.)*
