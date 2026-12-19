# DK-RMM on the UI scenarios: ground truth and false alarms

200 runs, rules only, 4,400 ticks, seeds 301–320: 9 page scenarios plus routing-control, 20 seeds each.
Normal and routing-control are the 40 fault-free runs. The ground truth was frozen in `GROUND_TRUTH.md`
before any run. Each fault run was judged with the project's collapse criterion (`stress/collapse.py`)
against its same-work twin: Normal for the message and SUB-ROUTE scenarios, routing-control for ON-OFF,
Shadow and Routing. DK-RMM was tested unchanged.

## Ground truth
Of 160 fault runs, 92 COLLAPSED (DK events), 67 DEGRADED and 1 STABLE.
All of ms-drop, ms-escalate and Shadow collapsed; ms-delay 16/20; ON-OFF 12/20; SUB-ROUTE 2/20; Routing wrong-nav 2/20; Routing detour 0/20.

## Results
Counts with 95% Clopper–Pearson intervals. CSD false = CSD in a fault-free run, or before the disruption starts.
RCT false = RCT in a fault-free or STABLE run. DK false = ecosystem DK in a run that did not collapse.
Delays are DK-RMM's first tick minus collapse_tick (negative = before the collapse).

| Scenario           |   Runs |   Collapsed | CSD false          | RCT false         | DK false           | CSD before collapse   | CSD lead (median ticks)   | RCT in collapse   | RCT − collapse (median)   | DK in collapse    | DK − collapse (median)   |
|:-------------------|-------:|------------:|:-------------------|:------------------|:-------------------|:----------------------|:--------------------------|:------------------|:--------------------------|:------------------|:-------------------------|
| default            |     20 |           0 | 1/20 (0.00–0.25)   | 0/20 (0.00–0.17)  | 0/20 (0.00–0.17)   | –                     | –                         | –                 | –                         | –                 | –                        |
| routing-control    |     20 |           0 | 20/20 (0.83–1.00)  | 20/20 (0.83–1.00) | 2/20 (0.01–0.32)   | –                     | –                         | –                 | –                         | –                 | –                        |
| ms-drop            |     20 |          20 | 1/20 (0.00–0.25)   | –                 | –                  | 20/20 (0.83–1.00)     | 245                       | 20/20 (0.83–1.00) | +1355                     | 20/20 (0.83–1.00) | +1355                    |
| ms-delay           |     20 |          16 | 1/20 (0.00–0.25)   | –                 | 4/4 (0.40–1.00)    | 16/16 (0.79–1.00)     | 1257                      | 16/16 (0.79–1.00) | +313                      | 16/16 (0.79–1.00) | +354                     |
| ms-escalate        |     20 |          20 | 1/20 (0.00–0.25)   | –                 | –                  | 20/20 (0.83–1.00)     | 499                       | 20/20 (0.83–1.00) | +1126                     | 20/20 (0.83–1.00) | +1126                    |
| p7-onoff           |     20 |          12 | 1/20 (0.00–0.25)   | –                 | 6/8 (0.35–0.97)    | 12/12 (0.74–1.00)     | 1524                      | 12/12 (0.74–1.00) | -535                      | 12/12 (0.74–1.00) | -56                      |
| shadow-charge-work |     20 |          20 | 1/20 (0.00–0.25)   | –                 | –                  | 20/20 (0.83–1.00)     | 1265                      | 20/20 (0.83–1.00) | -505                      | 20/20 (0.83–1.00) | -185                     |
| subroute-wrong-nav |     20 |           2 | 1/20 (0.00–0.25)   | 1/1 (0.03–1.00)   | 3/18 (0.04–0.41)   | 2/2 (0.16–1.00)       | 1646                      | 2/2 (0.16–1.00)   | -86                       | 0/2 (0.00–0.84)   | –                        |
| routing-wrong-nav  |     20 |           2 | 1/20 (0.00–0.25)   | –                 | 14/18 (0.52–0.94)  | 2/2 (0.16–1.00)       | 647                       | 2/2 (0.16–1.00)   | -187                      | 1/2 (0.01–0.99)   | +113                     |
| routing-detour     |     20 |           0 | 1/20 (0.00–0.25)   | –                 | 20/20 (0.83–1.00)  | –                     | –                         | –                 | –                         | –                 | –                        |
| pooled             |    200 |          92 | 29/200 (0.10–0.20) | 21/41 (0.35–0.67) | 49/108 (0.36–0.55) | 92/92 (0.96–1.00)     | 947                       | 92/92 (0.96–1.00) | +354                      | 89/92 (0.91–0.99) | +646                     |

The same rows are in `summary.csv`; one row per run is in `results.csv`.

## True and false alarms
One row per stage, counted per run, 95% Clopper–Pearson intervals. Truth = the frozen ground truth (COLLAPSED = DK event).

| Stage   |   TP |   FN |   FP |   TN | Detection rate TP/(TP+FN)   | False-alarm rate FP/(FP+TN)   | Precision TP/(TP+FP)   | Negatives judged                                            |
|:--------|-----:|-----:|-----:|-----:|:----------------------------|:------------------------------|:-----------------------|:------------------------------------------------------------|
| CSD     |   92 |    0 |   29 |  171 | 1.00 (0.96–1.00)            | 0.14 (0.10–0.20)              | 0.76 (0.67–0.83)       | 40 fault-free runs + the pre-fault window of 160 fault runs |
| RCT     |   92 |    0 |   21 |   20 | 1.00 (0.96–1.00)            | 0.51 (0.35–0.67)              | 0.81 (0.73–0.88)       | 40 fault-free + 1 STABLE run (67 DEGRADED not judged)       |
| DK      |   89 |    3 |   49 |   59 | 0.97 (0.91–0.99)            | 0.45 (0.36–0.55)              | 0.64 (0.56–0.72)       | all 108 runs that did not collapse                          |

The same rows are in `alarm_tables.csv`.

## True and false alarms by scenario
Truth as above: CSD negatives are fault-free runs and the pre-fault window of each fault run; RCT negatives are fault-free and STABLE runs (DEGRADED not judged); DK negatives are all runs that did not collapse.

### CSD

| Scenario           |   Runs |   TP |   FN |   FP |   TN | Detection TP/(TP+FN)   |   False-alarm FP/(FP+TN) |
|:-------------------|-------:|-----:|-----:|-----:|-----:|:-----------------------|-------------------------:|
| default            |     20 |    0 |    0 |    1 |   19 | –                      |                     0.05 |
| routing-control    |     20 |    0 |    0 |   20 |    0 | –                      |                     1    |
| ms-drop            |     20 |   20 |    0 |    1 |   19 | 1.00                   |                     0.05 |
| ms-delay           |     20 |   16 |    0 |    1 |   19 | 1.00                   |                     0.05 |
| ms-escalate        |     20 |   20 |    0 |    1 |   19 | 1.00                   |                     0.05 |
| p7-onoff           |     20 |   12 |    0 |    1 |   19 | 1.00                   |                     0.05 |
| shadow-charge-work |     20 |   20 |    0 |    1 |   19 | 1.00                   |                     0.05 |
| subroute-wrong-nav |     20 |    2 |    0 |    1 |   19 | 1.00                   |                     0.05 |
| routing-wrong-nav  |     20 |    2 |    0 |    1 |   19 | 1.00                   |                     0.05 |
| routing-detour     |     20 |    0 |    0 |    1 |   19 | –                      |                     0.05 |
| all                |    200 |   92 |    0 |   29 |  171 | 1.00                   |                     0.14 |

### RCT

| Scenario           |   Runs |   TP |   FN |   FP |   TN | Detection TP/(TP+FN)   | False-alarm FP/(FP+TN)   | DEGRADED with RCT (not judged)   |
|:-------------------|-------:|-----:|-----:|-----:|-----:|:-----------------------|:-------------------------|:---------------------------------|
| default            |     20 |    0 |    0 |    0 |   20 | –                      | 0.00                     | 0/0                              |
| routing-control    |     20 |    0 |    0 |   20 |    0 | –                      | 1.00                     | 0/0                              |
| ms-drop            |     20 |   20 |    0 |    0 |    0 | 1.00                   | –                        | 0/0                              |
| ms-delay           |     20 |   16 |    0 |    0 |    0 | 1.00                   | –                        | 4/4                              |
| ms-escalate        |     20 |   20 |    0 |    0 |    0 | 1.00                   | –                        | 0/0                              |
| p7-onoff           |     20 |   12 |    0 |    0 |    0 | 1.00                   | –                        | 8/8                              |
| shadow-charge-work |     20 |   20 |    0 |    0 |    0 | 1.00                   | –                        | 0/0                              |
| subroute-wrong-nav |     20 |    2 |    0 |    1 |    0 | 1.00                   | 1.00                     | 17/17                            |
| routing-wrong-nav  |     20 |    2 |    0 |    0 |    0 | 1.00                   | –                        | 18/18                            |
| routing-detour     |     20 |    0 |    0 |    0 |    0 | –                      | –                        | 20/20                            |
| all                |    200 |   92 |    0 |   21 |   20 | 1.00                   | 0.51                     | 67/67                            |

### DK

| Scenario           |   Runs |   TP |   FN |   FP |   TN | Detection TP/(TP+FN)   | False-alarm FP/(FP+TN)   |
|:-------------------|-------:|-----:|-----:|-----:|-----:|:-----------------------|:-------------------------|
| default            |     20 |    0 |    0 |    0 |   20 | –                      | 0.00                     |
| routing-control    |     20 |    0 |    0 |    2 |   18 | –                      | 0.10                     |
| ms-drop            |     20 |   20 |    0 |    0 |    0 | 1.00                   | –                        |
| ms-delay           |     20 |   16 |    0 |    4 |    0 | 1.00                   | 1.00                     |
| ms-escalate        |     20 |   20 |    0 |    0 |    0 | 1.00                   | –                        |
| p7-onoff           |     20 |   12 |    0 |    6 |    2 | 1.00                   | 0.75                     |
| shadow-charge-work |     20 |   20 |    0 |    0 |    0 | 1.00                   | –                        |
| subroute-wrong-nav |     20 |    0 |    2 |    3 |   15 | 0.00                   | 0.17                     |
| routing-wrong-nav  |     20 |    1 |    1 |   14 |    4 | 0.50                   | 0.78                     |
| routing-detour     |     20 |    0 |    0 |   20 |    0 | –                      | 1.00                     |
| all                |    200 |   89 |    3 |   49 |   59 | 0.97                   | 0.45                     |

The same rows are in `alarm_tables_by_scenario.csv`.

## False alarms
- **Normal:** CSD 1/20, RCT 0/20, DK 0/20. The one CSD is seed 303 at tick 61. Every scenario starts the same way, so that same reading is also the only CSD before a disruption in the fault runs (8/160).
- **routing-control (no fault, hospital trailer at 1802):** CSD 20/20 (19 at tick 1841), RCT 20/20 (19 at tick 2021, the first tick after the warm-up), DK 2/20. The trailer by itself sets off CSD and RCT.
- **DK in runs that did not collapse:** 49/108. Fault-free 2/40; DEGRADED fault runs 47/67 (by scenario: {'ms-delay': '4/4', 'p7-onoff': '6/8', 'routing-detour': '20/20', 'routing-wrong-nav': '14/18', 'subroute-wrong-nav': '3/17'}).
- **RCT:** all 67 DEGRADED fault runs had an RCT too. Under the frozen rule those don't count as false; only the STABLE run does (1/1).

## Detection in the 92 collapses
- CSD came before the collapse in 92/92 (median lead 947 ticks).
- RCT fired in 92/92, a median +354 ticks from collapse_tick. 78/92 first RCTs fell on tick 2021, where the warm-up ends, so this timing measures the warm-up, not the monitor.
- DK fired in 89/92, a median +646 ticks from collapse_tick.


