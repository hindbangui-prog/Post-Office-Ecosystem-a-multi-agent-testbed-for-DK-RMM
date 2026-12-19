# Ground truth, UI-scenario experiment (frozen 2026-12-17T21:07:35Z, before any run)

Code: SHA-256 over post_office/**/*.py and ui_experiment_run.py = `d29b879823f818541330598b9a2d54d0b93e78f0c759fcb2feb43fd927f0a1b4` (141 files).
Collapse criterion `post_office/stress/collapse.py` SHA-256 `82c2c1fadd30fdab1eeabda2e618415c3b9d8a7bb94025cbcde2eab10119b948`; DK-RMM criticality.py `4e6ddb356ef87a0d`, monitor.py `cbb1dbd449e7b4cc` (first 16 hex).

## Runs
Rules only, 4,400 ticks, seeds 301-320 (used by no calibration or earlier experiment).
Fault-free runs: `default` (Normal) and `routing-control` (Normal plus the hospital consignment 1400-3400 and the trailer at 1802, honest agents).

| Scenario | Disruption starts (its schedule) | Same-work twin | DK-event type (user's table) |
|---|---|---|---|
| ms-drop | 400 | default | misinformation / communication cascade |
| ms-delay | 400 | default | misinformation / communication cascade |
| ms-escalate | 400 | default | communication cascade, then coordination collapse (ROUTING down from 2500) |
| p7-onoff | 1200 | routing-control | coordination collapse (agent misbehaviour ON-OFF) |
| shadow-charge-work | 1200 | routing-control | energy cascade (charging refused) |
| subroute-wrong-nav | 400 | default | coordination collapse (wrong navigation) |
| routing-wrong-nav | 1400 | routing-control | coordination collapse (wrong navigation) |
| routing-detour | 1400 | routing-control | energy cascade / coordination (far detours) |

ON-OFF's twin, routing-control, also has a trailer at 1802 that ON-OFF lacks (chosen in the chat).

## DK event (ground truth), read from the facility only
A fault run is DK-positive when `collapse.classify(run_rows, twin_rows)` with the project's default
parameters returns COLLAPSED: throughput (parcels dispatched over 250 ticks) below half the twin's and the
backlog above the twin's by more than 5 (and not falling, or the dock refusing more than the twin) on every
tick of a 300-tick run; or no dispatch for 400 ticks while the twin dispatched, held to the end.
Onset = `collapse_tick`. DEGRADED and STABLE runs are DK-negative. Fault-free runs are DK-negative.
DK-RMM's readings play no part in this verdict.

## Scoring (DK-RMM unchanged, warm-up 1,900 ticks included)
- CSD false alarm: any CSD reading in a fault-free run, or in a fault run before its disruption starts.
- RCT false alarm: any RCT reading in a fault-free run or in a STABLE fault run.
- DK false alarm: any ecosystem DK reading in a run that is not COLLAPSED.
- Detection: RCT and DK at any reading in a COLLAPSED run (tick and delay from collapse_tick reported);
  CSD before collapse_tick, with its lead.
- Rates with 95% Clopper-Pearson intervals; false alarms also per 10^4 ticks of the runs that can carry them.
- Limitation stated in advance: faults start inside the warm-up, so RCT/DK timing near onset is not judged.
