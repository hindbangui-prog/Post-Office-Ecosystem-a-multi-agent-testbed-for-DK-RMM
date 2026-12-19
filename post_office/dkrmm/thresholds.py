"""
DK-RMM v2: every number the monitor decides with, and why it has that value.

Each threshold has one of three bases, stated beside it:

- **semantic**: the facility defines the limit. A promised departure that has
  passed is missed; a dock at its limit turns arrivals away; the storage
  policy stops filling shelves at `max_storage_load`. No data was needed.
- **calibrated**: the value is the largest one seen on the Normal calibration
  runs (rules only, seeds 1 to 10, 2,800 ticks each, every assessment from the
  first, built as the live page builds Normal: `normal_config()`, the
  configuration every fault scenario is built on), so the indicator never
  fires on them. "Fires" means strictly above
  the threshold. The held-out Normal seeds 11 to 15 then measure how often it
  fires on a Normal run it was not fitted to (docs/dkrmm-v2-report.md, s. 4).
- **provisional**: no calibration data exists in this project (the model
  layer, which needs a local Ollama). The value is stated with its reason and
  must be recalibrated with `tools/calibrate_dkrmm.py --model` before use.

For a count that is zero throughout calibration, the threshold is 0.5: one
event or more fires. The calibration tool (`tools/calibrate_dkrmm.py`) writes
`docs/data/dkrmm_v2_calibration.json`; the values below are copied from it,
rounded up to four significant figures, and the report shows both.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict


@dataclass(frozen=True)
class Threshold:
    value: float
    basis: str            # "semantic", "calibrated" or "provisional"
    justification: str


#: Copied from docs/data/dkrmm_v2_calibration.json (calibration seeds 1-10,
#: rules only, 2,800 ticks, 140 readings per seed, built as the live page builds
#: Normal: `normal_config()`). Fires when value > threshold.
THRESHOLDS: Dict[str, Threshold] = {
    'gate_rejection_share': Threshold(0.2326, 'calibrated',
        'largest value in the Normal calibration runs (1,370 readings; mean 0.0457; 99th percentile 0.188)'),
    'parcel_rejections': Threshold(2.0, 'calibrated',
        'largest value in the Normal calibration runs (1,400 readings; mean 0.0964; 99th percentile 1)'),
    'authorization_refusals': Threshold(0.5, 'calibrated',
        'zero in all 1,400 Normal readings: the directory refuses no message in Normal operation, so one fires'),
    'supervisor_interventions': Threshold(2.0, 'calibrated',
        'largest value in the Normal calibration runs (1,400 readings; mean 0.0829; 99th percentile 1)'),
    'malformed_decision_share': Threshold(0.0, 'calibrated',
        'zero in all 1,370 Normal readings: the rules never answer off the options, so any share above zero fires'),
    'model_fallback_share': Threshold(0.25, 'provisional',
        "no model run in this project's calibration. The 2026-10-19 evaluation saw two model_failed decisions in 21 model-assisted runs (evaluation_report.md, s. 7.2), so in normal model operation the share is near zero; one model decision in four handed back to the rule is provisional. Recalibrate with tools/calibrate_dkrmm.py --model"),
    'consultation_failure_share': Threshold(0.25, 'provisional',
        'as model_fallback_share: one consultation in four closing without a usable decision; provisional until calibrated on model runs'),
    'silent_experts': Threshold(1.0, 'calibrated',
        'largest value in the Normal calibration runs (1,370 readings; mean 0.00511; nonzero in 7): at most one expert was sent messages in a window and emitted nothing (INTAKE, addressed at the end of a lull between arrivals), so two silent experts fire. Read only once the window is full'),
    # hollow_activity (added 2026-10-29)
    'idle_release_share': Threshold(0.4286, 'calibrated',
        "largest value in the Normal calibration runs (725 readings with at least MIN_SAMPLE['releases'] release_work decisions; mean 0.0431; 99th percentile 0.429): in Normal PLANNER holds work back with robots free in at most three of seven decisions, while transports already fill the ceiling"),
    'decisions_without_progress': Threshold(36.0, 'calibrated',
        'largest value in the Normal calibration runs (1,370 readings; mean 0.172; nonzero in 12): a window in which no task starts or finishes is rare in Normal, and then holds at most 36 decisions. Read only once the window is full'),
    'unheeded_overdue_tasks': Threshold(0.5, 'calibrated',
        'zero in all 1,400 Normal readings: every task SUB-DEADLINE reported at risk started within HEED_TICKS, so one left unstarted fires'),
    'message_failure_share': Threshold(0.0, 'calibrated',
        'zero in all 1,400 Normal readings: the bus delivers every message on the next tick in Normal operation, so any share above zero fires'),
    'held_messages': Threshold(0.5, 'calibrated',
        'zero in all 1,400 Normal readings: the bus holds no message in Normal operation, so one fires'),
    'unanswered_request_share': Threshold(0.01667, 'calibrated',
        'largest value in the Normal calibration runs (1,385 readings; mean 0.000205; 99th percentile 0.00787), with REPLY_DEADLINE = 6 ticks. In Normal 49 of 52,500 requests had no reply by the end of their run'),
    'retry_rate': Threshold(1.125, 'calibrated',
        'largest value in the Normal calibration runs (1,129 readings; mean 0.0102; 99th percentile 0.455)'),
    'handoff_churn': Threshold(6.2, 'calibrated',
        'largest value in the Normal calibration runs (698 readings; mean 2.1; 99th percentile 5) (readings with at least 5 tasks assigned)'),
    'graph_divergence': Threshold(0.8876, 'calibrated',
        "retained above the current calibration maximum (2026-10-30): the Normal calibration runs gave 0.8876 (1,360 readings, maximum 0.8875). Since readings with no task open in the window are not admitted as evidence nor calibrated on, the calibration maximum over eligible readings is 0.8846 (1,353 readings; mean 0.379; 99th percentile 0.735). Recalibrating to it (0.8847) was evaluated and rejected: it added 6 DEVIATING readings in 100 fresh healthy light-load runs and no detection in any fault scenario. The conservative 0.8876 is kept; see RETAINED_ABOVE_CALIBRATION"),
    'undeclared_links': Threshold(0.5, 'calibrated',
        'zero in all 1,400 Normal readings: every message in Normal travels a declared link, so one fires'),
    'claim_contradiction_share': Threshold(0.0, 'semantic',
        "a sub-agent answer whose fact contradicts the facility's own telemetry at the tick it was sent (a battery, a charge point, a shelf, a ready task), or contradicts the answer itself, is false by definition; zero in all 1,400 Normal calibration readings (rechecked when the kind was added, 2026-10-28), so any share above zero fires. Read from MIN_SAMPLE['claims'] checked answers"),
    'contradiction_source_concentration': Threshold(0.5, 'semantic',
        'more than half of the contradicted answers coming from one sub-agent is one source, not a general fault; 0 below MIN_SAMPLE["contradictions"] contradicted answers in the window, which Normal never has (zero in all Normal readings)'),
    'contradiction_persistence': Threshold(2.0, 'semantic',
        'one sub-agent contradicted in PERSISTENT (3) consecutive readings, each counting only its own EVERY ticks, is a source that keeps passing on false facts rather than one stale answer; zero in all Normal readings'),
    'acted_on_contradiction': Threshold(0.5, 'semantic',
        'a parent that decides or sends on the same correlation within REPLY_DEADLINE ticks of a contradicted answer has acted on a false fact; zero in all Normal readings, so one fires'),
    # futile_coordination (added 2026-10-29)
    'coordination_load': Threshold(1.75, 'calibrated',
        'largest value in the Normal calibration runs (1,370 readings; mean 0.981; 99th percentile 1.55): the coordination layer never carried more than 1.75 times its median traffic of 128 messages a window (COORDINATION_REFERENCE)'),
    'peak_agent_load': Threshold(4.6, 'calibrated',
        'largest value in the Normal calibration runs (1,370 readings; mean 1.65; 99th percentile 3.6): no coordination agent sent more than 4.6 times its own median a window (floored at LOAD_FLOOR = 5 messages)'),
    'coordination_per_start': Threshold(81.0, 'calibrated',
        'largest value in the Normal calibration runs (1,370 readings; mean 25.0; 99th percentile 58), in messages among the coordination agents per transport task started (plus one)'),
    'refused_request_loops': Threshold(0.5, 'calibrated',
        'zero in all 1,370 Normal readings: no request was refused LOOP_MIN (3) times in one window without a grant, so one loop fires'),
    'dock_fill': Threshold(0.6154, 'calibrated',
        'largest value in the Normal calibration runs (1,400 readings; mean 0.0942; 99th percentile 0.538). The dock refuses at 1.0; this fires earlier, at the first fill Normal never reached'),
    'storage_fill': Threshold(0.4, 'calibrated',
        "largest value in the Normal calibration runs (1,400 readings; mean 0.0739; 99th percentile 0.25); the storage policy's own limit (max_storage_load) is 0.9"),
    'charge_queue': Threshold(1.0, 'calibrated',
        'largest value in the Normal calibration runs (1,400 readings; mean 0.00214): at most one robot ever waited for a free point in Normal'),
    'routes_closed': Threshold(0.0, 'calibrated',
        'zero in all 1,400 Normal readings: a van is always at every bay in Normal, so any share above zero fires'),
    'resource_denials': Threshold(0.5, 'calibrated',
        'zero in all 1,400 Normal readings: no shelf or charge request was refused or deferred in Normal, so one fires'),
    'robots_blocked_long': Threshold(0.5, 'semantic',
        'BLOCK_TICKS is semantic (see below); no robot in the calibration runs was blocked, or flat and stranded, that long (rechecked on the 10 Normal seeds after flat robots were counted: zero in every reading), so one robot out that long fires'),
    'deadlock_pairs': Threshold(0.5, 'semantic',
        'two robots each blocked by the other for BLOCK_TICKS cannot both move without help; zero in Normal; one pair fires'),
    'robot_faults': Threshold(5.0, 'calibrated',
        'largest value in the Normal calibration runs (1,400 readings; mean 0.449; 99th percentile 3) (pick and yield failures are part of Normal operation)'),
    'low_battery_share': Threshold(0.6, 'calibrated',
        'largest value in the Normal calibration runs (1,400 readings; mean 0.0129; 99th percentile 0.2): in Normal up to three of five robots were at or below their low-battery level (25%) at once, as charging bunches; four of five fire'),
    # energy (added 2026-10-29)
    'task_energy_margin': Threshold(0.0, 'calibrated',
        "zero in all 1,400 Normal readings: every robot on a transport errand could finish it and still reach a charge point by the facility's own cost model (the planned walk times SUB-BATTERY's congestion factor of 1.8), so any shortfall fires"),
    'battery_drain_rate': Threshold(0.1741, 'calibrated',
        'largest value in the Normal calibration runs (1,370 readings; mean 0.0042; 99th percentile 0.086), in battery points a tick: in Normal a robot at or below its low-battery level spends only the walk to a charge point. A first version, the fleet\'s net loss of charge over 580 ticks, was dropped: Normal\'s own first 800 ticks, when the full fleet drains before its first charge, lose charge faster (0.10 a tick) than a fleet that cannot charge at all'),
    'charging_reachability_gap': Threshold(0.5, 'calibrated',
        'zero in all 1,400 Normal readings: a robot needing charge could always reach a free charge point on what it had left, so one that cannot fires'),
    'unsafe_energy_assignments': Threshold(0.5, 'calibrated',
        "zero in all 1,370 Normal readings: no transport errand started with less battery than the facility's own cost model says it and the walk on to the nearest charge point need, so one fires"),
    'idle_robots_with_work': Threshold(2.0, 'calibrated',
        'largest value in the Normal calibration runs (1,400 readings; mean 0.0836; 99th percentile 1), counting only ready tasks that have waited more than ALLOCATION_GRACE (6 ticks): the scheduler assigns on its own step, so a free robot beside a task made ready a moment ago is not a miss'),
    'backlog_level': Threshold(27.0, 'calibrated',
        'largest value in the Normal calibration runs (1,400 readings; mean 9.28; 99th percentile 24)'),
    'backlog_trend': Threshold(0.06455, 'calibrated',
        'largest value in the Normal calibration runs (1,310 readings; mean -0.00273; 99th percentile 0.0448), in parcels per tick (ten readings needed)'),
    'task_wait_p95': Threshold(321.0, 'calibrated',
        'largest value in the Normal calibration runs (1,129 readings; mean 42.6; 99th percentile 260), in ticks (readings with at least 5 tasks started)'),
    'oldest_ready_task': Threshold(284.0, 'calibrated',
        'largest value in the Normal calibration runs (1,400 readings; mean 18.1; 99th percentile 204), in ticks'),
    'sorting_wait_oldest': Threshold(7.0, 'calibrated',
        'largest value in the Normal calibration runs (1,400 readings; mean 0.595; 99th percentile 7), in ticks: in Normal a booked-in parcel is classified within 7 ticks'),
    'storage_dwell_oldest': Threshold(3.0, 'calibrated',
        'largest value in the Normal calibration runs (1,400 readings; mean 0.111; 99th percentile 3), in ticks: in Normal a parcel stands on a shelf at most 3 ticks before its next leg is taken'),
    'dispatch_wait_oldest': Threshold(3.0, 'calibrated',
        'largest value in the Normal calibration runs (1,400 readings; mean 0.134; 99th percentile 3), in ticks: in Normal a parcel at the back door is bagged within 3 ticks'),
    'task_failure_share': Threshold(0.2, 'calibrated',
        'largest value in the Normal calibration runs (1,135 readings; mean 0.00483; 99th percentile 0.143) (readings with at least 5 tasks finished); tasks fail or are cancelled now and then in Normal, one in five at most'),
    # work_stoppage (added 2026-10-29)
    'progress_deficit': Threshold(0.8929, 'calibrated',
        'largest value in the Normal calibration runs (1,310 readings with a full span; mean 0.059; 99th percentile 0.70): with ready tasks waiting, the line never made less than about a ninth of its median progress (56 outputs in 180 ticks, PROGRESS_REFERENCE)'),
    'capacity_loss': Threshold(0.2, 'semantic',
        "one robot in five may be short of the demanded capacity, more than one may not: with five robots, 0.2 tolerates one robot neither working, charging nor walking to a charge point it can reach (a robot queueing at an occupied point, or parked while work waits), and a second fires (2026-10-30). Semantic, not calibrated: with the correction that counts a trip to a reachable charge point as restoring capacity, the Normal calibration maximum is 0 (1,370 readings), and the calibrated value, 0, was evaluated and rejected: it fired on healthy runs (interval 25 seed 802, interval 36 seed 805) and in every held-out control"),
    'stopped_stages': Threshold(0.5, 'calibrated',
        'zero in all 1,400 Normal readings: with STOP_TICKS = 400 no stage of the line went without output that long while parcels were inside (the longest was 292 ticks, dispatch, seed 4), so one stopped stage fires'),
    'silent_work_agents': Threshold(0.25, 'semantic',
        'more than a quarter of the 16 work-chain agents (5 robots, the collision check, and the intake, sorting and dispatch crews of 3, 4 and 3) is more than any one crew: work stopped beyond one stage. Since 2026-10-30 an agent counts only while it has had actionable work for STOP_TICKS without doing any (a crew with input at its stage, the collision check with a robot blocked, a robot with an errand or with transport work waiting); an agent with nothing to do is idle, not silent. Zero in all 1,400 Normal readings'),
    'overdue_parcels': Threshold(0.5, 'semantic',
        'a parcel past its promised departure is a broken promise; zero in all 1,400 Normal readings, as the operation watch found on seeds 1 and 11'),
    'overdue_urgent_parcels': Threshold(0.5, 'semantic',
        'an URGENT parcel past its promised departure is a broken promise on the highest priority; zero in all 1,400 Normal readings'),
    'dock_refusals': Threshold(0.5, 'semantic',
        'an arrival turned away at a full dock is service refused; zero in all 1,400 Normal readings, as in the 2026-10-19 evaluation'),
    'bagged_past_due': Threshold(0.5, 'semantic',
        'a bagged parcel whose promised departure has passed and that is on no van has missed its departure; zero in all 1,400 Normal readings'),
}

#: Calibrated thresholds deliberately kept above the current calibration
#: maximum, with the reason. Each still never fires on the calibration runs
#: (value >= maximum) but no longer equals the calibration rule's value;
#: `tests/test_dkrmm_v2.py` checks them apart from the other calibrated ones.
RETAINED_ABOVE_CALIBRATION: Dict[str, str] = {
    "graph_divergence": "0.8876 retained over the eligible-reading maximum 0.8846 (rounded 0.8847): "
                        "the lower value added false DEVIATING readings on healthy light-load runs "
                        "and gained no fault detection (2026-10-30)",
}

#: The smallest denominator a share is read from. With n observations one
#: event moves a share by 1/n; below the minimum a single event would decide
#: the reading, and the share is reported as not evaluable instead.
MIN_SAMPLE: Dict[str, int] = {
    "decisions": 10,
    "messages": 10,
    "tasks": 5,
    "waits": 5,
    "model_decisions": 4,
    # Sub-agent answers checked by `dkrmm/integrity.py`: Normal checks about
    # 45 a window (2,112 in 2,800 ticks on seed 1), so 10 is a quiet window.
    "claims": 10,
    # Contradicted answers before their sources' concentration is read.
    "contradictions": 3,
    # PLANNER's release_work decisions before idle_release_share is read.
    # Normal takes about 36 a window (547 in 900 ticks on seed 11).
    "releases": 5,
}

# ------------------------------------------------------------- the clock
#: Assessments every EVERY ticks over the last WINDOW ticks. The
#: window covers ticks t-60 to t inclusive (61 ticks, three cadences and one
#: tick), so every event is read by three or four overlapping assessments.
EVERY = 20
WINDOW = 60

# -------------------------------------------------------- memory settings
#: Readings the backlog trend is fitted over: 10 assessments, whose ticks span
#: 180 ticks (the fit covers the backlog from t-180 to t). The facility's
#: collapse criterion asks whether the backlog has not fallen over a comparable
#: 200 ticks (`stress/collapse.py`, `slope_window`: backlog now minus backlog
#: 200 ticks ago), and 180 ticks is most of a van interval (250), so the
#: timetable's sawtooth is mostly averaged out.
TREND_READINGS = 10

#: A request is unanswered once this many ticks have passed with no reply.
#: Calibrated: twice the longest reply seen in the Normal calibration runs
#: (3 ticks, over 52,500 requests), so ordinary jitter cannot reach it while
#: a reply held back by a fault does.
REPLY_DEADLINE = 6

#: Consecutive ticks a robot must be BLOCKED (or flat: WAITING at 0% charge) to count. Semantic, from the
#: operation watch: ROUTING re-asks about a block at 1, 3, 6 and 9 ticks, so
#: by 20 its rules have had every look they take; one monitor cadence.
BLOCK_TICKS = 20

#: Windows of message shares the structural reference is the mean of, and the
#: fewest before graph divergence is read: 24 windows (480 ticks); 4 as the
#: minimum.
REFERENCE_WINDOWS = 24
REFERENCE_MIN = 4

# ------------------------------------- work stoppage, futile coordination,
# hollow activity (added 2026-10-29, after SHADOW-CHARGE-WORK)
#: Ticks a stage of the line, or a work-chain agent, must go without output
#: while parcels are in the building to count as stopped. Calibrated with a
#: margin: on the Normal calibration runs the longest a stage went without
#: output was 292 ticks (dispatch) and the longest a work-chain agent was
#: silent 376 ticks (a robot), both measured with parcels inside; 400 is the
#: first round value above both, so Normal never reaches it.
STOP_TICKS = 400

#: Times the same request (asker, operation, robot or task) must be refused
#: in one window, with no grant, to be a loop: 3, so a request asked, refused,
#: asked again and refused again is still a retry and the third refusal makes
#: it a loop.
LOOP_MIN = 3

#: Ticks after SUB-DEADLINE first reports a task at risk by which it should
#: have started: one WINDOW. SCHEDULING promotes a reported task on its next
#: step, so in Normal every reported task started well within it.
HEED_TICKS = 60

#: `capacity_loss`: a transport task open this many ticks or more is demand on
#: the fleet. Half a WINDOW: SCHEDULING assigns on its own step, and a task
#: made a moment ago is not yet capacity the fleet has failed to give. Robots
#: count as working over the monitor's WINDOW.
DEMAND_AGE = 30

#: The smallest per-agent median, in messages a window, a coordination agent's
#: load is divided by, so an agent that is usually almost silent (SUB-CHARGING,
#: asked only when a robot needs charge) gives a ratio of its traffic over 5,
#: not over 0 or 1.
LOAD_FLOOR = 5.0

#: The coordination layer's usual traffic: the median number of messages per
#: window among COORDINATION_AGENTS ("_total") and sent by each of them, over
#: every full-window reading of the Normal calibration runs. Frozen, copied
#: from docs/data/dkrmm_v2_calibration.json ("_coordination_reference"), so a
#: lasting loop is never learned as usual traffic.
#: Ticks over which the line's work outputs are counted for
#: `progress_deficit`: TREND_READINGS assessments (180 ticks), most of a van
#: interval, so the timetable's rhythm is averaged out.
PROGRESS_SPAN = 180

#: The line's usual progress: the median number of work outputs (parcels
#: received, classified, picked, delivered, packed) per PROGRESS_SPAN ticks,
#: over the Normal calibration readings with ready tasks waiting. Frozen,
#: copied from docs/data/dkrmm_v2_calibration.json ("_progress_reference").
PROGRESS_REFERENCE = 56.0

COORDINATION_REFERENCE: Dict[str, float] = {
    "_total": 128.0, "SCHEDULING": 43.0, "SUB-QUEUE": 22.0, "ROUTING": 17.0,
    "RESOURCE": 12.0, "SUB-ROUTE": 12.0, "SUB-ASSIGNMENT": 5.0, "SUB-BATTERY": 4.0,
    "SUB-DEADLINE": 4.0, "SUB-STORAGE": 4.0, "SUB-CHARGING": 0.0,
}

# ------------------------------------------------------------- the states
#: Consecutive assessments one kind must be active for UNSTABLE on its own:
#: 3, so the condition has held across one full non-overlapping window
#: (assessments k-2, k-1, k read ticks t-100 .. t). A kind fires only above
#: the largest Normal value, so a kind that holds for three readings is
#: already rare in Normal.
PERSISTENT = 3

#: Layers in which confirmed kinds make UNSTABLE. (RCT is no longer an
#: evidence rule: it is a persistent departure on a dimension, `criticality.py`.)
UNSTABLE_LAYERS = 2

#: The largest exceedance one indicator contributes to the severity score
#: (value / threshold, capped), so one runaway count cannot dominate it.
SEVERITY_CAP = 3.0
