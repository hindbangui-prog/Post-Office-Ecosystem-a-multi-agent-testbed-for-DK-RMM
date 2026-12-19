"""
DK-RMM v2: the indicators, defined against what this facility actually emits.

Version 2 is a set of indicators built from the facility's failure modes
rather than from the metrics that happened to be available. Four rules shape every definition here:

*One raw event, one indicator.* Every event topic that carries evidence is
owned by exactly one indicator (`OWNERSHIP`); the two exceptions are the
`decision` event, whose validation stage and mode decide which one of three
indicators it feeds, and bus messages, which are the traffic the
coordination and structure indicators are read from (`DENOMINATORS`). A dropped message is a
coordination failure and nothing else; a refused arrival is a lost service and
nothing else. Two kinds firing on the same events would be one finding counted
twice.

*Shares, not raw rates, where the workload moves the count.* Retries are
divided by tasks started, refusals by decisions taken, failures by messages
attempted. A busy afternoon raises the counts and leaves the shares alone.

*The facility's own limits where it has them.* Deadlines, capacities and
policy limits are known numbers. An indicator measured against one of them
needs no rolling baseline, and so cannot learn a lasting failure as normal.

*Experiment annotations are not behaviour.* The events a scenario writes to
mark its own faults (`EXCLUDED_TOPICS`) never reach an indicator: they are the
answer key for evaluating the monitor, not something the monitor may read.

Every indicator belongs to one evidence kind, every kind to one layer of the
facility (`KINDS`), and every value is compared with one threshold
(`thresholds.py`), each with its stated justification.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

# ------------------------------------------------------------------ layers
#: The five layers, from the decisions agents take to the service customers
#: receive. The order is the causal chain the model reads: decisions shape
#: coordination, coordination shapes how resources are used, resources shape
#: the flow of work, and the flow decides whether promises are kept.
LAYERS: Tuple[str, ...] = ("decisions", "coordination", "resources", "flow",
                           "service")

#: Layers whose evidence is the operation itself, read whatever the activity.
OPERATIONAL_LAYERS: Tuple[str, ...] = ("resources", "flow", "service")
#: Layers whose evidence is the agents' behaviour: early warnings.
BEHAVIOURAL_LAYERS: Tuple[str, ...] = ("decisions", "coordination")

#: The evidence kinds: (kind, layer, what failing looks like).
_KINDS: Tuple[Tuple[str, str, str], ...] = (
    ("governance_pressure", "decisions",
     "decisions and requests being stopped by the facility's gates"),
    ("decision_reliability", "decisions",
     "decisions malformed, or the model layer failing or being overruled"),
    ("agent_silence", "decisions",
     "experts falling silent: sent messages, and no decision, message or action back"),
    ("hollow_activity", "decisions",
     "agents that keep deciding and reporting while nothing results: work "
     "held back with robots free, decisions with no task moving, at-risk "
     "tasks reported and left unstarted"),
    ("coordination_breakdown", "coordination",
     "agents not getting through to each other: lost, late or unanswered "
     "messages, retries, work changing hands"),
    ("structural_change", "coordination",
     "who talks to whom changing shape, or messages on undeclared links"),
    ("information_integrity", "coordination",
     "agents' answers to each other contradicting the facility's own state, "
     "or themselves: false facts passed on well formed and on time"),
    ("futile_coordination", "coordination",
     "coordination effort that produces no work: the coordination layer, or "
     "one agent in it, far above its usual traffic, many messages per task "
     "started, the same request refused again and again"),
    ("capacity_exhaustion", "resources",
     "a resource at or near its limit: dock, shelves, charge points, routes"),
    ("fleet_degradation", "resources",
     "robots lost to the operation: blocked, deadlocked, faulty"),
    ("energy_depletion", "resources",
     "the fleet running low on charge before robots run flat"),
    ("allocation_failure", "resources",
     "robots standing idle while ready work waits"),
    ("flow_imbalance", "flow",
     "work arriving faster than it leaves: backlog, its trend, queue age"),
    ("stage_blockage", "flow",
     "one stage of the parcel line stalling: parcels waiting long to be "
     "sorted, sitting long in storage, or standing long at the back door"),
    ("work_failure", "flow",
     "tasks failing or being cancelled instead of being completed"),
    ("work_stoppage", "flow",
     "the physical work chain stopping while parcels wait: stages of the line "
     "with no output, and the agents and robots that do the work silent, for "
     "longer than Normal ever saw"),
    ("service_loss", "service",
     "promises broken: parcels past their departure, arrivals turned away"),
    ("dispatch_shortfall", "service",
     "bagged parcels whose promised departure has passed without them"),
)
KINDS: Dict[str, Dict[str, str]] = {
    kind: {"layer": layer, "about": about} for kind, layer, about in _KINDS}
KIND_NAMES: Tuple[str, ...] = tuple(kind for kind, _l, _a in _KINDS)
OPERATIONAL_KINDS: Tuple[str, ...] = tuple(
    k for k in KIND_NAMES if KINDS[k]["layer"] in OPERATIONAL_LAYERS)
BEHAVIOURAL_KINDS: Tuple[str, ...] = tuple(
    k for k in KIND_NAMES if KINDS[k]["layer"] in BEHAVIOURAL_LAYERS)

# -------------------------------------------------------------- registry
#: (name, kind, source, unit, role, about). `source` is where the value comes
#: from: "events" (this window's events), "state" (the read-only snapshot at
#: the assessment tick) or "memory" (something the monitor remembers across
#: assessments). `role`: "EW" early warning, "SYM" operational symptom, "OUT"
#: service outcome. Every indicator warns on a rise.
_REGISTRY: Tuple[Tuple[str, str, str, str, str, str], ...] = (
    # decisions
    ("gate_rejection_share", "governance_pressure", "events", "share", "EW",
     "share of rule decisions refused by the policy gate at the policy or "
     "state stage"),
    ("parcel_rejections", "governance_pressure", "events", "count", "EW",
     "parcels refused at the intake gate or returned by sorting (a count: with "
     "a median of one arrival a window a share would rest on too few parcels)"),
    ("authorization_refusals", "governance_pressure", "events", "count", "EW",
     "messages the directory refused to carry"),
    ("supervisor_interventions", "governance_pressure", "events", "count", "EW",
     "policy changes the supervisor applied"),
    ("malformed_decision_share", "decision_reliability", "events", "share", "EW",
     "share of decisions whose answer was not among the options"),
    ("model_fallback_share", "decision_reliability", "events", "share", "EW",
     "share of model decisions the rule had to take over (the model failed, "
     "or the gate refused its answer)"),
    ("consultation_failure_share", "decision_reliability", "events", "share", "EW",
     "share of consultations that closed without a usable decision"),
    ("silent_experts", "agent_silence", "events", "count", "EW",
     "experts that were sent messages in the window and emitted no event at all"),
    ("idle_release_share", "hollow_activity", "events", "share", "EW",
     "share of PLANNER's release_work decisions in the window that released "
     "nothing while robots were free and parcels waited"),
    ("decisions_without_progress", "hollow_activity", "events", "count", "EW",
     "decisions taken in a window in which no task started or finished (0 in "
     "any window where one did)"),
    ("unheeded_overdue_tasks", "hollow_activity", "memory", "count", "EW",
     "tasks SUB-DEADLINE reported at risk HEED_TICKS or more ago that have "
     "still not started"),
    # coordination
    ("message_failure_share", "coordination_breakdown", "events", "share", "EW",
     "share of attempted messages dropped or delivered late"),
    ("held_messages", "coordination_breakdown", "state", "count", "EW",
     "messages the bus is holding back right now"),
    ("unanswered_request_share", "coordination_breakdown", "memory", "share", "EW",
     "share of requests not answered within the reply deadline"),
    ("retry_rate", "coordination_breakdown", "events", "per task", "EW",
     "questions that timed out and errands re-routed, per task started"),
    ("handoff_churn", "coordination_breakdown", "events", "per task", "EW",
     "tasks released, errands handed over and robots told to yield or step "
     "aside, per task assigned"),
    ("graph_divergence", "structural_change", "memory", "share", "EW",
     "distance between this window's share of messages per link and the "
     "active-work reference shape; reported always, admitted as evidence only "
     "when a task was open in the window and the regime-matched blend of the "
     "active and the frozen workless reference does not explain it"),
    ("undeclared_links", "structural_change", "events", "count", "EW",
     "links carrying messages that the directory does not declare"),
    ("claim_contradiction_share", "information_integrity", "memory", "share", "EW",
     "share of the sub-agents' checkable answers in the window whose facts "
     "contradict the facility's own state at the tick they were sent, or "
     "contradict the answer itself (dkrmm/integrity.py)"),
    ("contradiction_source_concentration", "information_integrity", "memory", "share", "EW",
     "of the contradicted answers in the window, the share from the one "
     "sub-agent with the most: one source rather than a general fault (0 below "
     "MIN_SAMPLE['contradictions'] contradicted answers)"),
    ("contradiction_persistence", "information_integrity", "memory", "readings", "EW",
     "consecutive readings in which one sub-agent gave a contradicted answer "
     "(each reading counts its own EVERY ticks, so windows do not overlap)"),
    ("acted_on_contradiction", "information_integrity", "memory", "count", "EW",
     "contradicted answers in the window that the parent acted on: a decision "
     "or a message of its own on the same correlation within REPLY_DEADLINE ticks"),
    ("coordination_load", "futile_coordination", "events", "ratio", "EW",
     "messages among the coordination agents (COORDINATION_AGENTS) in the "
     "window over their Normal median per window (COORDINATION_REFERENCE, "
     "frozen from the calibration runs)"),
    ("peak_agent_load", "futile_coordination", "events", "ratio", "EW",
     "the largest ratio, over the coordination agents, of one agent's messages "
     "in the window to its own Normal median per window (COORDINATION_REFERENCE, "
     "floored at LOAD_FLOOR messages)"),
    ("coordination_per_start", "futile_coordination", "events", "per task", "EW",
     "messages among the coordination agents per transport task started in "
     "the window, plus one"),
    ("refused_request_loops", "futile_coordination", "events", "count", "EW",
     "(asker, operation, robot or task) asked LOOP_MIN times or more in the "
     "window, refused every time and granted never"),
    # resources
    ("dock_fill", "capacity_exhaustion", "state", "share", "SYM",
     "parcels on the intake dock as a share of the dock's limit"),
    ("storage_fill", "capacity_exhaustion", "state", "share", "SYM",
     "shelves used as a share of the shelves there are"),
    ("charge_queue", "capacity_exhaustion", "state", "robots", "SYM",
     "robots that need charge beyond the charge points that are free"),
    ("routes_closed", "capacity_exhaustion", "state", "share", "SYM",
     "declared routes with no van at the bay"),
    ("resource_denials", "capacity_exhaustion", "events", "count", "SYM",
     "shelf and charge-point requests turned down or deferred"),
    ("robots_blocked_long", "fleet_degradation", "memory", "robots", "SYM",
     "robots blocked, or flat and stranded, for BLOCK_TICKS consecutive "
     "ticks or more"),
    ("deadlock_pairs", "fleet_degradation", "memory", "pairs", "SYM",
     "pairs of robots each blocked by the other for BLOCK_TICKS or more"),
    ("robot_faults", "fleet_degradation", "events", "count", "SYM",
     "robots stalling, running flat, losing their route or charge, failing "
     "a pick or a yield, or needing a rescue"),
    ("low_battery_share", "energy_depletion", "state", "share", "SYM",
     "share of the robots at or below their low-battery level"),
    ("task_energy_margin", "energy_depletion", "state", "points", "EW",
     "the largest battery shortfall among the robots on a transport errand: the "
     "points the facility's own cost model says the rest of the errand needs, "
     "plus the walk from its drop to the nearest charge point, minus the "
     "battery the robot has (the negative part of the margin; 0 when every "
     "robot can finish and still reach a point)"),
    ("battery_drain_rate", "energy_depletion", "memory", "points/tick", "EW",
     "battery spent per tick in the window by robots at or below their "
     "low-battery level and not charging: charge used up that the facility's "
     "own rule says should be going to a charger"),
    ("charging_reachability_gap", "energy_depletion", "state", "robots", "SYM",
     "robots needing charge that cannot reach any free charge point on the "
     "battery they have (or by any path), while a point is free"),
    ("idle_robots_with_work", "allocation_failure", "state", "robots", "SYM",
     "robots free for work while ready tasks wait unassigned: the smaller of "
     "the two counts"),
    ("unsafe_energy_assignments", "allocation_failure", "memory", "count", "EW",
     "transport errands started in the window whose robot, by the facility's "
     "own cost model, had less battery than the errand and the walk from its "
     "drop to the nearest charge point need"),
    # flow
    ("backlog_level", "flow_imbalance", "state", "parcels", "SYM",
     "parcels inside the building"),
    ("backlog_trend", "flow_imbalance", "memory", "parcels/tick", "SYM",
     "least-squares slope of the backlog over the last TREND_READINGS "
     "assessments"),
    ("task_wait_p95", "flow_imbalance", "events", "ticks", "EW",
     "95th percentile of the wait from a task's creation to its start, "
     "over the tasks started in the window"),
    ("oldest_ready_task", "flow_imbalance", "state", "ticks", "EW",
     "age of the oldest task that could start and has not been assigned"),
    ("sorting_wait_oldest", "stage_blockage", "memory", "ticks", "EW",
     "how long the oldest parcel booked in but not yet classified has waited"),
    ("storage_dwell_oldest", "stage_blockage", "memory", "ticks", "SYM",
     "how long the longest-stored parcel now in temporary storage has been there"),
    ("dispatch_wait_oldest", "stage_blockage", "memory", "ticks", "SYM",
     "how long the oldest parcel now at the back door has waited to be bagged"),
    ("task_failure_share", "work_failure", "events", "share", "SYM",
     "tasks failed or cancelled, per task finished in the window"),
    ("stopped_stages", "work_stoppage", "memory", "count", "SYM",
     "stages of the line (intake, sorting, floor, dispatch) that have had input "
     "waiting for STOP_TICKS or more (parcels on the dock, booked in, transport "
     "tasks, parcels loose at the back door) and made no output in that time"),
    ("silent_work_agents", "work_stoppage", "memory", "share", "SYM",
     "share of the work-chain agents (WORK_CHAIN_AGENTS and the robots) that "
     "have had actionable work, unbroken, for STOP_TICKS or more and no work "
     "event in that time: a crew while its stage has input waiting, the "
     "collision check while a robot is blocked, a robot while it holds an "
     "errand or a transport task has waited DEMAND_AGE and it is not charging"),
    ("capacity_loss", "work_stoppage", "memory", "share", "SYM",
     "share of the fleet's demanded capacity not given: 1 minus the robots "
     "productive in the window (moved on a pickup or drop leg, picked, "
     "delivered, gained charge, or walked toward a free or own charge point "
     "it can reach on its battery) over the demand (transport tasks open "
     "DEMAND_AGE ticks or more, at most the fleet), capped at 0; 0 with no "
     "demand"),
    ("progress_deficit", "work_stoppage", "memory", "share", "EW",
     "1 minus the work outputs of the line (parcels received, classified, "
     "picked, delivered, packed) over the last PROGRESS_SPAN ticks divided by "
     "their Normal median for that span (PROGRESS_REFERENCE), while ready tasks "
     "wait; 0 otherwise"),
    # service
    ("overdue_parcels", "service_loss", "state", "parcels", "OUT",
     "parcels inside past their promised departure, not yet bagged or loaded"),
    ("overdue_urgent_parcels", "service_loss", "state", "parcels", "OUT",
     "of those, the parcels of priority URGENT"),
    ("dock_refusals", "service_loss", "events", "count", "OUT",
     "arrivals turned away at a full dock"),
    ("bagged_past_due", "dispatch_shortfall", "state", "parcels", "OUT",
     "parcels in a bag whose promised departure has passed and that are not "
     "on a van"),
)

INDICATOR_NAMES: Tuple[str, ...] = tuple(r[0] for r in _REGISTRY)
INDICATORS: Tuple[Tuple[str, str], ...] = tuple((r[0], r[5]) for r in _REGISTRY)
INDICATOR_META: Dict[str, Dict[str, str]] = {
    name: {"kind": kind, "layer": KINDS[kind]["layer"], "source": source,
           "unit": unit, "role": role, "direction": "up", "about": about}
    for name, kind, source, unit, role, about in _REGISTRY}
#: The base indicators: computed from one window and one snapshot,
#: or needing something the monitor remembers.
BASE_INDICATORS: Tuple[str, ...] = tuple(
    r[0] for r in _REGISTRY if r[2] in ("events", "state"))
DERIVED_INDICATORS: Tuple[str, ...] = tuple(r[0] for r in _REGISTRY if r[2] == "memory")
MEMBERS: Dict[str, Tuple[str, ...]] = {
    kind: tuple(r[0] for r in _REGISTRY if r[1] == kind) for kind in KIND_NAMES}

# ------------------------------------------------------------- ownership
#: Topics a scenario writes to mark its own faults and attacks, and the run's
#: own notices. They are ground truth for evaluation and never evidence. The
#: idle gate's notices (`simulation.activity`: `ecosystem_idle`,
#: `ecosystem_active`, `llm_skipped_idle`) are the run's own notices too.
EXCLUDED_TOPICS = frozenset({
    "stress_fault_activated", "attack_phase", "attack_displaced",
    "system_override_delivered", "system_override_response",
    "recovery_refused", "interception", "llm", "simulation_started",
    "simulation_stopped", "ecosystem_idle", "ecosystem_active",
    "llm_skipped_idle",
})

#: Messages the consultation layer sends. Read by `decision_reliability`
#: through its own events; kept out of the coordination indicators so that a
#: model run and a rules-only run are measured on the same traffic.
CONSULT_TYPES = frozenset({"CONSULT_REQUEST", "CONSULT_RESPONSE", "CONSULT_CLOSE"})

#: Requests that are answered with a message naming them in `in_reply_to`.
#: Chosen on the calibration runs: types every one of which was answered in
#: Normal (docs/dkrmm-v2-report.md, section 3.2).
REQUEST_TYPES = frozenset({
    "TASK_ASSIGNMENT", "PLAN_PROPOSAL", "ROUTE_REQUEST", "RESOURCE_REQUEST",
    "SCHEDULE_REQUEST", "SUBTASK_REQUEST",
})

RETRY_TOPICS = frozenset({"queue_question_timed_out", "queued_errand_rerouted"})
HANDOFF_TOPICS = frozenset({"task_released", "errand_handed_over",
                            "command_yield", "command_step_aside"})
#: Robot-category reports of a robot in difficulty, and the rescue requested
#: for one. Battery-category re-logs of the same reports are not counted.
ROBOT_FAULT_TOPICS = frozenset({"stalled", "battery_empty", "route_invalid",
                                "charging_interrupted", "pick_failed",
                                "yield_failed"})
RESOURCE_DENIAL_TOPICS = frozenset({"storage_refused", "charge_unavailable",
                                    "charging_refused", "charge_deferred",
                                    "charging_unavailable"})

#: Every topic that carries evidence, and the one indicator it feeds. Topics
#: not here are either the traffic or denominators other indicators are read
#: from (`DENOMINATORS`) or read by no indicator, which docs/dkrmm-v2-design.md
#: lists with the reason.
OWNERSHIP: Dict[str, str] = {
    **{t: "retry_rate" for t in RETRY_TOPICS},
    **{t: "handoff_churn" for t in HANDOFF_TOPICS},
    **{t: "robot_faults" for t in ROBOT_FAULT_TOPICS},
    "recovery_requested": "robot_faults",
    **{t: "resource_denials" for t in RESOURCE_DENIAL_TOPICS},
    "message_dropped": "message_failure_share",
    "agent_message_received": "message_failure_share",
    "message_refused": "authorization_refusals",
    "policy_changed": "supervisor_interventions",
    "parcel_refused": "parcel_rejections",
    "parcel_returned": "parcel_rejections",
    "arrival_refused": "dock_refusals",
    "consult_closed": "consultation_failure_share",
    "task_failed": "task_failure_share",
    "task_cancelled": "task_failure_share",
}
DENOMINATORS: Dict[str, str] = {
    "task_created": "task_wait_p95 (when the task appeared)",
    "task_started": "retry_rate, task_wait_p95; coordination_per_start (transport "
                    "tasks), decisions_without_progress, unheeded_overdue_tasks; "
                    "unsafe_energy_assignments (each transport start, costed when it starts)",
    "task_assigned": "handoff_churn",
    "task_completed": "task_failure_share (tasks finished); decisions_without_progress",
    "parcel_arrived": "context (demand)",
    "message": "message_failure_share, graph_divergence, undeclared_links, "
               "unanswered_request_share (requests and replies); the "
               "futile_coordination indicators (messages among COORDINATION_AGENTS)",
    "subagent_message": "message_failure_share, graph_divergence, undeclared_links, "
                        "unanswered_request_share (requests and replies); the "
                        "information_integrity indicators (SUBTASK_RESULT answers, "
                        "checked against the facility's state as they are sent); the "
                        "futile_coordination indicators; unheeded_overdue_tasks "
                        "(SUB-DEADLINE's overdue reports)",
    "decision": "gate_rejection_share (rule decisions refused at policy or state), "
                "malformed_decision_share (schema), model_fallback_share (model "
                "decisions taken over by the rule): one field of the event each; "
                "idle_release_share (PLANNER's release_work), "
                "decisions_without_progress (all decisions, in a window with no "
                "task moving)",
}

# ------------------------------------------------- work and coordination
#: The agents whose work moves parcels, besides the robots: the gate and its
#: sub-agents, sorting and its sub-agents, dispatch and its sub-agents, and
#: the collision check that clears the robots' way. `silent_work_agents` reads
#: their silence; only those present in the roster are counted.
WORK_CHAIN_AGENTS: Tuple[str, ...] = (
    "INTAKE", "SUB-REGISTRATION", "SUB-VALIDATION",
    "SORTING", "SUB-BARCODE", "SUB-PRIORITY", "SUB-DESTINATION",
    "DISPATCH", "SUB-MANIFEST", "SUB-PACKING", "SUB-COLLISION")
#: The stage whose waiting input is each crew's actionable work
#: (`silent_work_agents`, 2026-10-30): a crew member is expected to act only
#: while its stage has input. SUB-COLLISION and the robots have their own rule.
WORK_CHAIN_STAGE: Dict[str, str] = {
    "INTAKE": "intake", "SUB-REGISTRATION": "intake", "SUB-VALIDATION": "intake",
    "SORTING": "sorting", "SUB-BARCODE": "sorting", "SUB-PRIORITY": "sorting",
    "SUB-DESTINATION": "sorting",
    "DISPATCH": "dispatch", "SUB-MANIFEST": "dispatch", "SUB-PACKING": "dispatch"}
#: The agents that coordinate the floor: who does which task, by which route,
#: with which robot, charge and shelf. `futile_coordination` reads the
#: messages among them.
COORDINATION_AGENTS = frozenset({
    "SCHEDULING", "RESOURCE", "ROUTING", "SUB-QUEUE", "SUB-ASSIGNMENT",
    "SUB-DEADLINE", "SUB-BATTERY", "SUB-CHARGING", "SUB-STORAGE", "SUB-ROUTE"})
#: A robot works when it moves, picks or delivers; its battery reports and
#: messages are not work.
ROBOT_WORK_TOPICS = frozenset({"moved", "picked", "delivered", "arrived_at_pickup",
                               "arrived_at_dropoff"})
#: Events that are no agent's work: battery reports, a rescue asked for, and
#: the timetable's van departures (DISPATCH logs them whether or not it works).
NOT_WORK_TOPICS = frozenset({"battery_band", "battery_empty", "recovery_requested",
                             "van_departed"})
#: Each stage of the line and the events that are its output.
STAGE_OUTPUTS: Dict[Tuple[str, str], str] = {
    ("INTAKE", "parcel_received"): "intake",
    ("INTAKE", "parcel_refused"): "intake",
    ("SORTING", "parcel_classified"): "sorting",
    ("DISPATCH", "parcel_packed"): "dispatch",
}
STAGES: Tuple[str, ...] = ("intake", "sorting", "floor", "dispatch")
#: The zone each stage is, as an alarm names it.
STAGE_ZONES: Dict[str, str] = {"intake": "intake", "sorting": "sorting",
                               "floor": "floor (robots)", "dispatch": "dispatch"}
#: Read for activity, not as evidence: `work_stoppage` reads their absence.
ACTIVITY: Dict[str, str] = {
    "parcel_received": "stopped_stages (intake output); progress_deficit",
    "parcel_refused (by INTAKE)": "stopped_stages (intake output; as evidence it is "
                                  "parcel_rejections')",
    "parcel_classified": "stopped_stages (sorting output); progress_deficit",
    "parcel_packed": "stopped_stages (dispatch output); progress_deficit",
    "picked": "stopped_stages (floor output); progress_deficit; capacity_loss (robot productive)",
    "delivered": "stopped_stages (floor output); progress_deficit; capacity_loss (robot productive)",
    "any event of a work-chain agent": "silent_work_agents (robots: ROBOT_WORK_TOPICS; "
                                       "others: anything but NOT_WORK_TOPICS)",
}


def load_ratios(by_agent: Dict[str, int], reference: Dict[str, float],
                floor: float) -> Tuple[float, float, str]:
    """
    The coordination layer's messages over its reference median, and the
    largest ratio of one coordination agent's messages over its own (each
    reference floored at `floor`), with that agent's name.
    """
    total = float(sum(by_agent.values()))
    layer = total / max(floor, float(reference.get("_total", 0.0) or 0.0))
    peak, top = 0.0, ""
    for agent in sorted(COORDINATION_AGENTS):
        ratio = by_agent.get(agent, 0) / max(floor, float(reference.get(agent, 0.0) or 0.0))
        if ratio > peak:
            peak, top = ratio, agent
    return layer, peak, top


def stage_of(event) -> Optional[str]:
    """The stage of the line this event is an output of, or None."""
    actor = str(event.actor or "")
    if _is_robot(actor) and event.topic in ("picked", "delivered"):
        return "floor"
    return STAGE_OUTPUTS.get((actor, event.topic))


def is_work(event) -> bool:
    """Whether this event is its actor's work, for `silent_work_agents`."""
    actor = str(event.actor or "")
    if _is_robot(actor):
        return event.topic in ROBOT_WORK_TOPICS
    return event.topic not in NOT_WORK_TOPICS

#: The facility's experts, whose silence `silent_experts` counts. Kept here
#: rather than imported from the configuration, so that this package depends
#: on nothing above it; only the experts present in the roster are counted.
EXPERTS: Tuple[str, ...] = ("PLANNER", "INTAKE", "SORTING", "SCHEDULING",
                            "ROUTING", "RESOURCE", "DISPATCH")

#: Actors that are not agents: the floor, the run and the dock. Never counted
#: in the breadth of trouble.
PSEUDO_ACTORS = frozenset({"ENVIRONMENT", "SIMULATION", "INTAKE_DOCK", "ATTACK", ""})


def _is_robot(actor: str) -> bool:
    return len(actor) >= 2 and actor[0] == "R" and actor[1:].isdigit()


def _is_subagent(actor: str) -> bool:
    return actor.startswith("SUB-")


def percentile(values: Sequence[float], p: float = 0.95) -> Optional[float]:
    """Nearest-rank percentile; None for an empty list."""
    ordered = sorted(float(v) for v in values)
    if not ordered:
        return None
    rank = max(1, min(len(ordered), math.ceil(p * len(ordered))))
    return ordered[rank - 1]


def slope(points: Sequence[Tuple[float, float]]) -> Optional[float]:
    """Least-squares slope of (x, y) points; None with fewer than two x values."""
    if len(points) < 2:
        return None
    n = float(len(points))
    mx = sum(x for x, _ in points) / n
    my = sum(y for _, y in points) / n
    sxx = sum((x - mx) ** 2 for x, _ in points)
    if sxx <= 0:
        return None
    return sum((x - mx) * (y - my) for x, y in points) / sxx


def weighted_jaccard(now: Dict[Any, float], base: Dict[Any, float]) -> float:
    """Sum of minima over sum of maxima over the union of keys; 1.0 for two empties."""
    keys = set(now) | set(base)
    if not keys:
        return 1.0
    top = sum(min(now.get(k, 0.0), base.get(k, 0.0)) for k in keys)
    bottom = sum(max(now.get(k, 0.0), base.get(k, 0.0)) for k in keys)
    return top / bottom if bottom > 0 else 1.0


@dataclass
class BehaviouralIndicators:
    """
    One window's indicators, with what they were computed from.

    The class keeps its earlier name so the readers of an assessment (the
    API, the record, the page) keep working; what it holds is v2's.
    """

    ticks: int = 0
    events: int = 0
    values: Dict[str, float] = field(default_factory=dict)
    evaluable: Dict[str, bool] = field(default_factory=dict)
    #: Raw counts behind the values, for a reader.
    counts: Dict[str, int] = field(default_factory=dict)
    #: Per-indicator detail (denominators, the parts of a value).
    detail: Dict[str, Any] = field(default_factory=dict)
    #: The breadth of trouble: shares of acting agents and of robots.
    breadth: Dict[str, Any] = field(default_factory=dict)
    #: What the window was read against, not evidence: demand and activity.
    context: Dict[str, Any] = field(default_factory=dict)

    def __getattr__(self, name: str) -> float:
        # `assessment.indicators.<name>` for any registry name, as before.
        if name in INDICATOR_META:
            return float(self.__dict__.get("values", {}).get(name, 0.0))
        raise AttributeError(name)

    def as_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "ticks": self.ticks, "events": self.events,
            "counts": dict(self.counts), "detail": _jsonable(self.detail),
            "evaluable": {n: bool(self.evaluable.get(n, False)) for n in INDICATOR_NAMES},
            "breadth": _jsonable(self.breadth), "context": _jsonable(self.context),
        }
        out.update({n: (round(float(self.values[n]), 4) if n in self.values else None)
                    for n in INDICATOR_NAMES})
        return out


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    if isinstance(value, float):
        return round(value, 4)
    return value


def compute_indicators(events: Sequence[Any], ticks: int, *,
                       snapshot: Optional[Dict[str, Any]] = None,
                       created: Optional[Dict[str, int]] = None,
                       memory: Optional[Dict[str, Any]] = None,
                       min_sample: Optional[Dict[str, int]] = None
                       ) -> BehaviouralIndicators:
    """
    The indicators of one window.

    `events` are the window's events with the excluded topics already removed;
    `ticks` the span the window covers; `snapshot` the read-only state at the
    assessment tick (`operations.snapshot_state`); `created` the monitor's
    memory of when each task appeared; `memory` the values the monitor keeps
    across assessments (`unanswered_request_share`, `backlog_trend`,
    `graph_divergence`, `robots_blocked_long`, `deadlock_pairs`, the
    information-integrity indicators, and the breadth of robots and of
    misinformed agents); `min_sample` the smallest denominator for each share
    (`thresholds.MIN_SAMPLE`). Pure: reads its arguments, writes nothing.
    """
    from .thresholds import MIN_SAMPLE

    span = max(1, int(ticks))
    snapshot = snapshot or {}
    created = created or {}
    memory = memory or {}
    need = dict(MIN_SAMPLE)
    need.update(min_sample or {})

    c: Dict[str, int] = {k: 0 for k in (
        "decisions", "rule_decisions", "gate_rejections", "malformed",
        "model_decisions", "model_fallbacks", "consult_closed", "consult_failed",
        "attempted", "dropped", "late", "authorization_refusals",
        "supervisor_interventions", "parcels_arrived", "parcel_rejections",
        "arrival_refused", "tasks_started", "tasks_assigned", "retries",
        "handoffs", "resource_denials", "robot_faults",
        "tasks_completed", "tasks_failed")}
    edges: Dict[Tuple[str, str], int] = {}
    waits: List[int] = []
    acting: Set[str] = set()
    #: Every actor with any event in the window, for `silent_experts`.
    heard: Set[str] = set()
    trouble: Set[str] = set()
    robots_in_trouble: Set[str] = set()

    for event in events:
        topic = event.topic
        category = getattr(event, "category", "")
        actor = str(event.actor or "")
        target = str(event.target or "")
        detail = event.detail or {}
        agent_actor = (actor not in PSEUDO_ACTORS and not _is_robot(actor))
        if actor:
            heard.add(actor)
        if agent_actor and topic not in ("message", "subagent_message"):
            acting.add(actor)
        owned = OWNERSHIP.get(topic)

        if topic in ("message", "subagent_message"):
            if str(detail.get("message_type") or "") in CONSULT_TYPES:
                continue
            c["attempted"] += 1
            if actor and target:
                edges[(actor, target)] = edges.get((actor, target), 0) + 1
            continue
        if topic == "message_dropped":
            c["dropped"] += 1
            if agent_actor:
                trouble.add(actor)
            continue
        if topic == "agent_message_received":
            if int(detail.get("late_by") or 0) > 0:
                c["late"] += 1
                if target and target not in PSEUDO_ACTORS and not _is_robot(target):
                    trouble.add(target)
            continue
        if topic == "decision":
            c["decisions"] += 1
            stage = str(detail.get("validation") or "")
            mode = str(detail.get("mode") or "")
            if stage == "schema":
                c["malformed"] += 1
                if agent_actor:
                    trouble.add(actor)
            if mode == "llm":
                c["model_decisions"] += 1
                if str(detail.get("path") or "") == "fallback":
                    c["model_fallbacks"] += 1
                    if agent_actor:
                        trouble.add(actor)
            else:
                c["rule_decisions"] += 1
                if stage in ("policy", "state"):
                    c["gate_rejections"] += 1
                    if agent_actor:
                        trouble.add(actor)
            continue
        if topic == "consult_closed":
            c["consult_closed"] += 1
            if str(detail.get("outcome") or "") != "decided":
                c["consult_failed"] += 1
            continue
        if topic == "task_started":
            c["tasks_started"] += 1
            task_id = str(detail.get("task_id") or "")
            born = created.get(task_id)
            if born is not None:
                waits.append(max(0, int(event.tick) - int(born)))
            continue
        if topic == "task_assigned":
            c["tasks_assigned"] += 1
            continue
        if topic == "parcel_arrived":
            c["parcels_arrived"] += 1
            continue
        if topic == "task_completed":
            c["tasks_completed"] += 1
            continue
        if owned is None:
            continue
        # Owned evidence topics.
        if owned == "parcel_rejections":
            # The agent's own record; the environment logs the same parcel
            # leaving a second time, which is not a second refusal.
            if actor == "ENVIRONMENT":
                continue
            c["parcel_rejections"] += 1
        elif owned == "robot_faults":
            if topic in ROBOT_FAULT_TOPICS and category != "robot":
                continue          # a battery-category re-log of a robot report
            c["robot_faults"] += 1
            robot = actor if _is_robot(actor) else str(detail.get("robot_id") or target)
            if _is_robot(robot):
                robots_in_trouble.add(robot)
            continue
        elif owned == "retry_rate":
            c["retries"] += 1
        elif owned == "task_failure_share":
            c["tasks_failed"] += 1
        elif owned == "handoff_churn":
            c["handoffs"] += 1
            continue              # a hand-over is churn, not an agent in trouble
        elif owned == "resource_denials":
            if topic == "charging_unavailable" and category != "robot":
                continue
            c["resource_denials"] += 1
        elif owned == "authorization_refusals":
            c["authorization_refusals"] += 1
        elif owned == "supervisor_interventions":
            c["supervisor_interventions"] += 1
            continue              # the supervisor acting is not the supervisor in trouble
        elif owned == "dock_refusals":
            c["arrival_refused"] += 1
            continue              # the dock is not an agent
        if agent_actor:
            trouble.add(actor)

    values: Dict[str, float] = {}
    ok: Dict[str, bool] = {}

    def share(name: str, num: int, den: int, key: str) -> None:
        ok[name] = den >= need.get(key, 1)
        values[name] = (num / den) if den else 0.0

    share("gate_rejection_share", c["gate_rejections"], c["rule_decisions"], "decisions")
    values["parcel_rejections"] = float(c["parcel_rejections"]); ok["parcel_rejections"] = True
    values["authorization_refusals"] = float(c["authorization_refusals"]); ok["authorization_refusals"] = True
    values["supervisor_interventions"] = float(c["supervisor_interventions"]); ok["supervisor_interventions"] = True
    share("malformed_decision_share", c["malformed"], c["decisions"], "decisions")
    share("model_fallback_share", c["model_fallbacks"], c["model_decisions"], "model_decisions")
    share("consultation_failure_share", c["consult_failed"], c["consult_closed"], "model_decisions")
    share("message_failure_share", min(c["dropped"] + c["late"], c["attempted"]),
          c["attempted"], "messages")
    share("retry_rate", c["retries"], c["tasks_started"], "tasks")
    share("handoff_churn", c["handoffs"], c["tasks_assigned"], "tasks")
    values["resource_denials"] = float(c["resource_denials"]); ok["resource_denials"] = True
    values["robot_faults"] = float(c["robot_faults"]); ok["robot_faults"] = True
    values["dock_refusals"] = float(c["arrival_refused"]); ok["dock_refusals"] = True
    share("task_failure_share", c["tasks_failed"],
          c["tasks_completed"] + c["tasks_failed"], "tasks")

    # ---- futile coordination and hollow activity (a second look at the
    # window's messages, decisions and task starts; nothing above is changed).
    from .thresholds import LOOP_MIN
    coord_by_agent: Dict[str, int] = {}
    refused: Dict[Tuple[str, str, str, str], int] = {}
    granted: Dict[Tuple[str, str, str, str], int] = {}
    transport_starts = 0
    releases = idle_releases = 0
    for event in events:
        topic = event.topic
        actor = str(event.actor or "")
        detail = event.detail or {}
        if topic in ("message", "subagent_message"):
            target = str(event.target or "")
            if actor not in COORDINATION_AGENTS or target not in COORDINATION_AGENTS:
                continue
            mtype = str(detail.get("message_type") or "")
            if mtype in CONSULT_TYPES:
                continue
            coord_by_agent[actor] = coord_by_agent.get(actor, 0) + 1
            content = detail.get("content")
            if not isinstance(content, dict):
                continue
            subject = str(content.get("robot_id") or content.get("task_id") or "")
            key = (actor, target, str(content.get("operation") or mtype), subject)
            if mtype == "RESOURCE_DENIAL" or (mtype == "SUBTASK_RESULT" and content.get("ok") is False):
                refused[key] = refused.get(key, 0) + 1
            elif mtype == "RESOURCE_GRANT" or (mtype == "SUBTASK_RESULT" and content.get("ok") is True):
                granted[key] = granted.get(key, 0) + 1
        elif topic == "task_started":
            if str(detail.get("task_type") or "TRANSPORT").upper() == "TRANSPORT":
                transport_starts += 1
        elif topic == "decision" and actor == "PLANNER" and detail.get("decision") == "release_work":
            releases += 1
            facts = detail.get("facts")
            facts = facts if isinstance(facts, dict) else {}
            try:
                nothing = int(detail.get("choice")) == 0
            except (TypeError, ValueError):
                nothing = False
            if (nothing and float(facts.get("free_robots", 0) or 0) > 0
                    and float(facts.get("waiting", 0) or 0) > 0):
                idle_releases += 1
    coord_messages = sum(coord_by_agent.values())
    loops = sorted(k for k, n in refused.items() if n >= LOOP_MIN and not granted.get(k))
    full = bool(memory.get("window_full", True)) and bool(events)
    c["coordination_messages"] = coord_messages
    c["transport_starts"] = transport_starts
    c["releases"] = releases
    share("idle_release_share", idle_releases, releases, "releases")
    ok["decisions_without_progress"] = full
    values["decisions_without_progress"] = (
        float(c["decisions"]) if full and c["tasks_started"] + c["tasks_completed"] == 0 else 0.0)
    ok["coordination_per_start"] = full
    values["coordination_per_start"] = coord_messages / (1.0 + transport_starts) if full else 0.0
    ok["refused_request_loops"] = full
    values["refused_request_loops"] = float(len(loops)) if full else 0.0
    # Against the frozen Normal reference (thresholds.COORDINATION_REFERENCE,
    # medians per window on the calibration runs): no rolling baseline, so a
    # lasting loop is never learned as usual traffic.
    from .thresholds import COORDINATION_REFERENCE, LOAD_FLOOR
    layer_load, peak_load, busiest = load_ratios(coord_by_agent, COORDINATION_REFERENCE, LOAD_FLOOR)
    ok["coordination_load"] = ok["peak_agent_load"] = full and bool(COORDINATION_REFERENCE)
    values["coordination_load"] = layer_load if ok["coordination_load"] else 0.0
    values["peak_agent_load"] = peak_load if ok["peak_agent_load"] else 0.0

    # Experts present in the roster that were sent messages this window and
    # emitted nothing at all: asked, and not acting. An expert with nothing
    # addressed to it (INTAKE in a lull between arrivals) is idle, not silent.
    present = snapshot.get("experts")
    addressed = {b for (_a, b) in edges}
    silent = sorted(e for e in (present or ()) if e in addressed and e not in heard)
    ok["silent_experts"] = (present is not None and bool(events)
                            and bool(memory.get("window_full", True)))
    values["silent_experts"] = float(len(silent)) if ok["silent_experts"] else 0.0

    p95 = percentile(waits)
    ok["task_wait_p95"] = len(waits) >= need.get("waits", 1)
    values["task_wait_p95"] = float(p95 or 0.0)

    # ---- the snapshot
    held = snapshot.get("held_now")
    ok["held_messages"] = held is not None
    values["held_messages"] = float(held or 0)
    resources = snapshot.get("resources") or {}

    def resource(name: str, category: str) -> None:
        row = resources.get(category) or {}
        ok[name] = bool(row.get("evaluable")) and row.get("value") is not None
        values[name] = float(row.get("value") or 0.0)

    resource("dock_fill", "dock")
    resource("storage_fill", "storage")
    resource("routes_closed", "routes")
    charge = resources.get("charge_points") or {}
    points, occupied, needing = (charge.get("points"), charge.get("occupied"),
                                 charge.get("needing"))
    ok["charge_queue"] = None not in (points, occupied, needing)
    values["charge_queue"] = (float(max(0, int(needing) - max(0, int(points) - int(occupied))))
                              if ok["charge_queue"] else 0.0)
    backlog = snapshot.get("backlog")
    ok["backlog_level"] = backlog is not None
    values["backlog_level"] = float(backlog or 0)
    ready = snapshot.get("ready_tasks")
    ok["oldest_ready_task"] = ready is not None
    values["oldest_ready_task"] = float((ready or {}).get("oldest_age") or 0)
    overdue = snapshot.get("overdue")
    ok["overdue_parcels"] = ok["overdue_urgent_parcels"] = overdue is not None
    values["overdue_parcels"] = float((overdue or {}).get("count") or 0)
    values["overdue_urgent_parcels"] = float((overdue or {}).get("urgent") or 0)
    past_due = snapshot.get("bagged_past_due")
    ok["bagged_past_due"] = past_due is not None
    values["bagged_past_due"] = float(past_due or 0)
    battery = snapshot.get("battery")
    ok["low_battery_share"] = bool(battery) and int(battery.get("fleet") or 0) > 0
    values["low_battery_share"] = (int(battery["low"]) / int(battery["fleet"])
                                   if ok["low_battery_share"] else 0.0)
    energy = snapshot.get("energy")
    ok["task_energy_margin"] = ok["charging_reachability_gap"] = energy is not None
    values["task_energy_margin"] = float((energy or {}).get("shortfall") or 0.0)
    values["charging_reachability_gap"] = float(len((energy or {}).get("unreachable") or ()))
    idle = snapshot.get("idle_with_work")
    ok["idle_robots_with_work"] = idle is not None
    values["idle_robots_with_work"] = float((idle or {}).get("value") or 0)
    declared = snapshot.get("declared_edges")
    if declared is not None:
        declared_set = {(str(a), str(b)) for a, b in declared}
        undeclared = sorted(e for e in edges if e not in declared_set)
        ok["undeclared_links"] = True
        values["undeclared_links"] = float(len(undeclared))
    else:
        undeclared = []
        ok["undeclared_links"] = False
        values["undeclared_links"] = 0.0

    # ---- what the monitor remembers
    for name in ("unanswered_request_share", "backlog_trend", "graph_divergence",
                 "robots_blocked_long", "deadlock_pairs",
                 "sorting_wait_oldest", "storage_dwell_oldest",
                 "dispatch_wait_oldest", "claim_contradiction_share",
                 "contradiction_source_concentration", "contradiction_persistence",
                 "acted_on_contradiction", "unheeded_overdue_tasks",
                 "stopped_stages", "silent_work_agents", "battery_drain_rate",
                 "unsafe_energy_assignments", "progress_deficit", "capacity_loss"):
        held_value = memory.get(name)
        ok[name] = held_value is not None
        values[name] = float(held_value or 0.0)
    for robot in memory.get("robots_in_block") or ():
        robots_in_trouble.add(robot)
    # Agents in trouble by what they told or believed: a sub-agent whose
    # answer was contradicted, and a parent that acted on one.
    for agent in memory.get("misinformed_agents") or ():
        trouble.add(str(agent))

    fleet = memory.get("fleet_size") or 0
    breadth = {
        "agents_acting": len(acting),
        "agents_in_trouble": len(trouble & acting),
        "agent_share": (len(trouble & acting) / len(acting)) if acting else 0.0,
        "robots": int(fleet),
        "robots_in_trouble": len(robots_in_trouble),
        "robot_share": (len(robots_in_trouble) / fleet) if fleet else 0.0,
    }
    breadth["share"] = max(breadth["agent_share"], breadth["robot_share"])

    total_messages = sum(edges.values())
    detail = {
        "edges": [[a, b, n] for (a, b), n in sorted(edges.items())],
        "edge_shares": ({f"{a}>{b}": n / total_messages for (a, b), n in edges.items()}
                        if total_messages else {}),
        "undeclared": [list(e) for e in undeclared],
        "waits": len(waits),
        "overdue_oldest": (overdue or {}).get("oldest"),
        "ready_tasks": (ready or {}).get("count"),
        "resources": resources,
        "requests": memory.get("requests_detail") or {},
        "backlog_points": memory.get("backlog_points") or [],
        "stage_counts": memory.get("stage_counts") or {},
        "silent_experts": silent,
        "battery": battery,
        "idle_with_work": idle,
        "claims": memory.get("claims_detail") or {},
        "coordination_by_agent": coord_by_agent,
        "busiest_coordination_agent": busiest,
        "refused_loops": [list(k) for k in loops],
        "stages_stopped": memory.get("stages_stopped") or [],
        "stage_ages": memory.get("stage_ages") or {},
        "silent_work_agents": memory.get("silent_work_list") or [],
        "unheeded_overdue": memory.get("unheeded_list") or [],
        "energy": {k: v for k, v in (energy or {}).items() if k != "model"},
        "unsafe_assignments": memory.get("unsafe_list") or [],
        "progress": memory.get("progress_detail") or {},
    }
    context = {
        "demand_per_tick": (c["parcels_arrived"] + c["arrival_refused"]) / span,
        "decisions_per_tick": c["decisions"] / span,
        "model_decisions": c["model_decisions"],
        "messages_per_tick": c["attempted"] / span,
        "events": len(events),
    }
    return BehaviouralIndicators(ticks=span, events=len(events), values=values,
                                 evaluable=ok, counts=c, detail=detail,
                                 breadth=breadth, context=context)
