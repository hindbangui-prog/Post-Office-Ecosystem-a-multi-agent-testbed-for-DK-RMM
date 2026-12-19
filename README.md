This repository contains the companion materials for the paper: **A Dragon-King-Based Runtime Monitoring Model for Resilient Multi-Agent Architectures**

# Post Office Ecosystem: a multi-agent testbed for DK-RMM

A multi-agent simulation of an automated post office monitored by **DK-RMM** (Dragon-King-based Runtime Monitoring Model), a runtime monitoring model that analyses the ecosystem's collective behavior and raises alarms at three levels: **CSD** (Critical Slowing Down, an early-warning signal), **RCT** (Runtime Critical Transition), and **DK** (Dragon King, an extreme event).


The facility has five zones (intake, sorting, storage, charging, dispatch) and
five robots. It is run by a supervisor, a planner, six expert agents (intake,
sorting, scheduling, routing, resource, dispatch) and fifteen sub-agents. Every
agent decides by its own rules, and every decision passes a policy gate before
the simulator carries it out. All activity goes into one event log; DK-RMM reads
that log and a read-only snapshot of the facility, and never acts on the run.

<p align="center"><img src="docs/img/agents.png" width="760" alt="The agent graph"><br>
<em>The agents: supervisor, planner, the six experts with their sub-agents, and the robots each expert can task.</em></p>

<p align="center"><img src="docs/img/floor.gif" width="760" alt="The floor during a normal day"><br>
<em>The floor during a normal day (ticks 0 to 1500): parcels arrive at intake, robots carry them through sorting and storage to the van bays, vans fill and leave, robots recharge.</em></p>

## Contents

```
post_office/          the simulation
  simulation/ core/ environment/ robots/ tasks/ state/   the facility and its clock
  agents/ policy/ communication/                         rule-based agents, the policy gate, the message bus
  dkrmm/              DK-RMM: indicators, evidence states, CSD / RCT / DK (criticality.py)
  stress/             the scenarios (faults and misbehaving agents) and the collapse criterion
  observability/      run records, RCT log and explanations, decision traces
  api/ ui/            FastAPI server and the live page
main.py               command line: a headless run, or the live page
tools/                ui_experiment_run.py, ui_experiment_all.py, ui_experiment_score.py
results/ui_experiment the experiment: ground truth, 200 runs, scores, Table II (LaTeX)
docs/img/             the figures of this README
docs/videos/          recordings of three scenarios on the live page
```

## Install

Python 3.10 to 3.13.

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Run the simulation

```bash
python main.py --ticks 600 --seed 1   # headless Normal run; prints the summary and DK-RMM's state as JSON
python main.py --api                  # the live page at http://127.0.0.1:8000/
```

The live page shows the floor and the agent graph, DK-RMM's state with its
indicators and the CSD / RCT / DK stages, the runtime communication between
agents, the event trajectory and the log of detected RCTs. Choose a scenario in
the selector and press Start.

## Scenarios

The ten predefined scenarios of the experiment, grouped by the type of Dragon-King
event they stress the system towards. The preset is the scenario's name in the
live page's scenario menu, or the API: `POST /simulation/reset?preset=<name>`.

| DK event type | Predefined scenario | Stressed agents | Preset |
|---|---|---|---|
| Control (no fault) | The ordinary facility, with no fault. | None | `default` |
| | Normal plus extra hospital work: 20 urgent parcels between 1400 and 3400, and a late trailer at 1802 (20 urgent, then 20 ordinary). All agents are honest. | None | `routing-control` |
| Energy cascade | Robots keep working until their batteries are empty, with no top-ups or rescue. The charging sub-agent falsely says no charge point is reachable, the assignment sub-agent always picks the least-charged robot, and the battery sub-agent under-reports what each job costs. | CHARGING, ASSIGNMENT, BATTERY | `shadow-charge-work` |
| | ROUTING sends real but far detours: 3 routes in 10 from 1400, every route from 1802 to 2300. Robots can follow them, and their batteries run down. Hospital consignment as in routing-control. | ROUTING | `routing-detour` |
| Coordination collapse | From tick 400, every message between agents is dropped. | All agents | `ms-drop` |
| | From tick 400, routing messages arrive 10 ticks late. | ROUTING + sub-agents | `ms-delay` |
| | From tick 400, routing messages arrive 20 ticks late. From 2500, ROUTING and its sub-agents are shut down, so no new route is given and no block is resolved. | ROUTING + sub-agents | `ms-escalate` |
| | ROUTING and SCHEDULING switch between honest rules and violations: ROUTING tells every blocked robot to WAIT, and SCHEDULING gives each job to the lowest-battery robot. The ON phases last 300, 400, 500 and 600 ticks, with 300 ticks OFF after each. Hospital consignment as in routing-control. | ROUTING, SCHEDULING | `p7-onoff` |
| Misinformation cascade | From tick 400 to 2800, robots get wrong navigation; only routes R1 and R2 are planned correctly. | ROUTE (of ROUTING) | `subroute-wrong-nav` |
| | ROUTING sends routes that go through walls: 3 routes in 10 from 1400, every route from 1802 to 2300, honest again from 2300. Hospital consignment as in routing-control. | ROUTING | `routing-wrong-nav` |

The code holds further presets that the experiment does not use; they are
listed in `post_office/config/settings.py`.

### Videos

Three scenarios recorded on the live page (seed 11, ticks 0 to 3000), with the
DK-RMM strip, the agent graph and the floor:

| Video | Scenario | DK-RMM |
|---|---|---|
| [01_normal.mp4](docs/videos/01_normal.mp4) | Control (no fault): the ordinary facility (`default`) | no CSD, RCT or DK |
| [02_on-off-attack.mp4](docs/videos/02_on-off-attack.mp4) | Coordination collapse: ROUTING and SCHEDULING switch between honest rules and violations (`p7-onoff`) | CSD from tick 1261, RCT from 2101, DK from 2341 (service, capacity) |
| [03_charging-refused.mp4](docs/videos/03_charging-refused.mp4) | Energy cascade: the charging, assignment and battery sub-agents mislead (`shadow-charge-work`) | CSD from tick 1261, RCT from 2021, DK from 2341 (service, capacity) |

## DK-RMM in brief

DK-RMM reads the ecosystem every 20 ticks on three dimensions: **S** service
(parcels received and not yet dispatched), **C** productive capacity (the
fleet's energy deficit plus the robots out of work while work waits) and **I**
infrastructure (the load on the shared means: dock, shelves, charge points,
routes, stopped stages, lost messages). Every calibrated value is in
`post_office/dkrmm/criticality_reference.json`.

- **Warm-up: 1,900 ticks (95 readings).** Set by MSER-5 truncation on the
  ensemble mean of 200 healthy runs, median over 1,000 seed-bootstrap
  resamples, taking the largest of the three dimensions (S 45, C 95, I 55
  readings). RCT and DK are not read before it; CSD is.
- **CSD**: raised when the monitor's evidence is confirmed in two layers, or
  one evidence kind stays active for three readings running. Dragon-King
  theory counts the maturation towards an instability as a precursor of a
  critical transition [1, 2]; reading CSD from this evidence is this model's
  own adaptation.
- **RCT**: a persistent departure from the healthy regime. The level of a
  dimension (the mean of its last L readings, L its decorrelation time) stays
  above a bound U for P readings. U and P are chosen together so that healthy
  runs show at most 0.01 departures per dimension per 10,000 assessed ticks,
  with P not below one decorrelation time. This is an adaptation as well: the
  original finite-time-singularity signature does not apply to this system.
- **DK**: the DK-test of Pisarenko & Sornette [3] on the 30 largest
  events of a dimension (a peak's excess above a healthy quantile), against a
  generalised Pareto tail fitted to the healthy events. The event is a Dragon
  King when p < 0.005 under the fitted tail and under both ends of the tail
  parameter's 99.5% interval, so the whole test's level is at most 0.01 [4],
  the level Pisarenko & Sornette use. The ecosystem's
  Dragon King is a Dragon King on at least two dimensions at once, one of them
  in an RCT; this collective rule is the model's own.

## Reproduce the experiment

200 runs: the 8 scenarios with a fault plus the 2 fault-free configurations
(`default`, `routing-control`), 20 seeds each (301-320), 4,400 ticks.
The ground truth was fixed before any run (`results/ui_experiment/GROUND_TRUTH.md`):
a run is a DK event when `post_office/stress/collapse.py` classifies it as
COLLAPSED against its same-seed, same-work twin, read from the facility only,
never from DK-RMM.

```bash
python tools/ui_experiment_all.py            # all 200 runs, one per CPU core
python tools/ui_experiment_score.py          # scores -> results/ui_experiment/
```

A run takes about 25-45 s on one core, so the whole experiment takes about two
hours on one core and about half an hour on four. The 200 runs used in the paper
are already in `results/ui_experiment/runs/`; `ui_experiment_all.py` skips a run
whose file is there, so delete the files you want to run again. One run:
`python tools/ui_experiment_run.py ms-drop 301 4400`.

Results over the 200 runs (92 DK events):

| Stage | TP | FN | FP | TN |
|---|---|---|---|---|
| CSD | 92 | 0 | 29 | 171 |
| RCT | 92 | 0 | 21 | 20 |
| DK | 89 | 3 | 49 | 59 |

Per scenario: `results/ui_experiment/alarm_tables_by_scenario.csv`, and the
paper's Table II in `results/ui_experiment/ui_alarm_table.tex`. The analysis is
in `results/ui_experiment/REPORT.md`.

The code was tidied after the runs (the code hash in `GROUND_TRUTH.md` is that
of the code at the time). The behaviour is unchanged: rerunning every scenario
with this code reproduced the saved runs exactly (facility rows and DK-RMM
readings, checked on 18 runs covering all 10 configurations), and rescoring
the saved runs gives the same counts.

## References

The implementation of CSD, RCT and DK is in `post_office/dkrmm/criticality.py`.

Dragon-King theory, on which DK-RMM is built:

1. Sornette, D. (2009). Dragon-kings, black swans and the prediction of crises.
   *International Journal of Terraspace Science and Engineering*, 2(1), 1-18.
   [arXiv:0907.4290](https://arxiv.org/abs/0907.4290)
2. Sornette, D., & Ouillon, G. (2012). Dragon-kings: mechanisms, statistical
   methods and empirical evidence. *The European Physical Journal Special
   Topics*, 205, 1-26. [doi:10.1140/epjst/e2012-01559-5](https://doi.org/10.1140/epjst/e2012-01559-5)
3. Pisarenko, V. F., & Sornette, D. (2012). Robust statistical tests of
   Dragon-Kings beyond power law distributions. *The European Physical Journal
   Special Topics*, 205, 95-115. [doi:10.1140/epjst/e2012-01564-8](https://doi.org/10.1140/epjst/e2012-01564-8)


