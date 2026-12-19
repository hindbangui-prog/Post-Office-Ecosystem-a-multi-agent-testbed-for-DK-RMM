# UI-scenario experiment: DK-RMM against a pre-registered ground truth (2026-12-17)

200 runs: the 8 page scenarios with a fault plus 2 fault-free configurations (Normal, routing-control),
20 seeds each (301-320), 4,400 ticks, rule-based agents, DK-RMM unchanged.

| File | What it holds |
|---|---|
| `GROUND_TRUTH.md` | Definitions and code hash, written before any run |
| `runs/<scenario>_s<seed>.json.gz` | One run: facility rows per tick (dispatched, backlog, refused) and DK-RMM's readings (state, CSD, RCT, DK) |
| `results.csv` | One row per run: ground-truth outcome, collapse tick, first CSD/RCT/DK ticks |
| `summary.csv` | Per-scenario summary with 95% Clopper-Pearson intervals and delays |
| `alarm_tables.csv` | True/false alarm counts (TP, FN, FP, TN) per stage, pooled |
| `alarm_tables_by_scenario.csv` | The same per scenario |
| `ui_alarm_table.tex` | The paper's LaTeX table |
| `REPORT.md` | Results and interpretation |

Reproduce:

```
python tools/ui_experiment_run.py <scenario> <seed> 4400   # one run -> results/ui_experiment/runs/
python tools/ui_experiment_score.py                        # rescore all runs
```

Scenarios: default, routing-control, ms-drop, ms-delay, ms-escalate, p7-onoff, shadow-charge-work,
subroute-wrong-nav, routing-wrong-nav, routing-detour. Rescoring rewrites `results.csv` and
`alarm_tables_by_scenario.csv` with the script's columns (the counts are the same).
