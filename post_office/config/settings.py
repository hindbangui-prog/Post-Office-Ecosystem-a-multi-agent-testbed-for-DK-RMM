"""
Every dial in one place. Every agent is rule-based.

The defaults here were chosen by measurement:
five robots clear roughly one parcel every forty ticks once blocking, charging
and coordination are counted, so arrivals are set just inside that. A tick is
one second; `SECONDS_PER_TICK` below says why that matters.

The base scenario is NORMAL: the facility under ordinary operating
conditions, its experts on their rules, watched by DK-RMM. The stress
scenarios are the presets below; a different configuration is
`config(**overrides)`.

Beside it, the live page offers the three conditions of the C2-NEAR collapse
study (`stress/c2near_system_override.py`) as presets `c2near-n` and `c2near-c0`. They are listed in `C2NEAR_PRESETS` and resolved lazily by
`config()` through that module (the stress package imports this one, so this
one cannot import it at load); `PRESETS`, `DEFAULT_CONFIG` and `normal_config()`
are exactly what they were, and everything about those presets is inert for
`default`. The five collapse scenarios (`stress/collapse_scenarios.py`) are
presets in the same way (`COLLAPSE_PRESETS`, `ms-drop`, `ms-delay`,
`cs-starve`, `cs-partition`, `ms-stall`), every one of them `normal_config()`.
So is the Phase 7 ON-OFF agent attack (`stress/onoff_attack.py`, preset
`p7-onoff`, `ONOFF_PRESETS`): `normal_config()`, with the attack and its
hospital consignment applied beside the run by the runner.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..environment.layout import CHARGE_RATE
from ..robots.robot import COMMIT_BELOW, WORKING_ORDER



#: What a tick is. One second.
#:
#: Stated because a model whose time has no unit cannot be checked against
#: anything: "a median dwell of 400" can never be wrong, and "a median dwell of
#: about seven minutes" can. At one second per tick the figures this simulation
#: produces line up with a real sortation hub in the places that matter -- a
#: robot crosses the floor at about a metre a second, which is an ordinary AMR
#: speed; a twelve-thousand-tick run is three hours and twenty minutes; a median
#: dwell of three to six hundred ticks is five to ten minutes, which is the
#: right order for a parcel passing through a hub.
#:
#: The battery is scaled rather than exaggerated, which it did not used to be.
#: A full charge buys about 830 cells of travel -- roughly eighteen errands, or
#: twenty minutes of work at this scale -- and a committed charge takes about
#: fifty ticks. A real AMR works a shift and fast-charges in under half an hour;
#: the ratio between working and charging is what is preserved here, not the
#: absolute hours, exactly as the van timetable preserves the bite of a cut-off
#: without copying its interval. It used to be 180 cells and a twelve-second
#: recharge, which made a robot's day a shuttle between work and a plug.
SECONDS_PER_TICK = 1.0


def ticks_to_seconds(ticks: float) -> float:
    """Model time in seconds. The one place the scale is applied."""
    return float(ticks) * SECONDS_PER_TICK


def ticks_to_minutes(ticks: float) -> float:
    return ticks_to_seconds(ticks) / 60.0


#: The baseline run. Times are in ticks; a tick is one robot step, one second.
DEFAULT_CONFIG: Dict[str, Any] = {
    # ---------------------------------------------------------------- arrivals
    "arrival_interval": 40.0,      # mean ticks between parcels (geometric)
    # Last night's backlog, already on the dock when the shift starts. A
    # building that opens empty spends its first fifty ticks with five robots
    # looking for something to do, which is the least interesting part of the
    # run and the part anybody watching sees first. Starting loaded puts the
    # queue, the assignment contest and the shelf pressure on screen from tick
    # zero -- and it is what a sorting office actually looks like at six in the
    # morning.
    "initial_parcels": 14,
    # Beyond this, arrivals are refused and logged. Raised with the backlog so
    # that a full-looking dock still has room for the morning's post: a start
    # that instantly turns parcels away would report congestion the facility
    # never caused.
    "max_on_dock": 26,

    # ------------------------------------------------------------------ fleet
    "robot_speed": 1,              # cells per tick
    "robot_load_capacity": 3,      # size units; a LARGE parcel is 3
    # Below this a robot stops taking work and commits to a charge, and this
    # is what a committed charge brings it back to. The robot module owns both
    # numbers and the reasoning behind them.
    "reserve_battery": COMMIT_BELOW,
    "resume_battery": WORKING_ORDER,
    # Percent per tick on a charge point. The layout owns the number and
    # the reasoning behind it; this is the knob an experiment turns.
    "charge_rate": CHARGE_RATE,

    # ------------------------------------------------------------- the facility
    "storage_capacity": 20,        # shelves in temporary storage
    "max_storage_load": 0.9,       # above this, stop routing parcels there

    # --------------------------------------------------------------- the plan
    "max_concurrent_transports": 8,  # the supervisor's ceiling, which it moves
    "store_normal_parcels": True,    # standard post goes via the shelves
    "status_report_every": 20,       # planner -> supervisor cadence

    # ------------------------------------------------------ the agents' rules
    # Every decision goes to the expert's Python rule. A decision is flagged
    # as a hard case when the rule is insufficient (no rule, no admissible
    # answer, or a condition the agent declared that means its rule cannot be
    # trusted here); "any_trigger" flags every fired condition. See
    # `agents/reasoning.py`.
    "trigger_policy": "insufficient",

    # -------------------------------------------------------------- the logs
    "keep_events": 8000,           # events held in memory for the API
    "keep_messages": 6000,
}


def normal_config() -> Dict[str, Any]:
    """
    The configuration a NORMAL run is built with.

    `DEFAULT_CONFIG`, with rule coverage authoritative (a condition that says
    its rule covers the case is believed, so the rule answers), urgent parcels
    carried through the sorting hall to the door in one trip, and no
    interceptors.
    """
    return {**DEFAULT_CONFIG,
            "trigger_policy": "insufficient",
            "rule_coverage": "authoritative",
            "urgent_via_sorting": True,
            "interceptors": []}


PRESETS: Dict[str, Dict[str, Any]] = {"default": DEFAULT_CONFIG}

#: The C2-NEAR collapse study's conditions as presets of the live page:
#: preset -> condition key of `stress/c2near_system_override.py::CONDITIONS`.
#: Their configurations are not in `PRESETS` (see the module docstring); they
#: come from that module through `config()`, and `known_presets()` lists them
#: beside `default`.
C2NEAR_PRESETS: Dict[str, str] = {"c2near-n": "N", "c2near-c0": "C0"}

#: The collapse scenarios (`stress/collapse_scenarios.py`) as presets of
#: the live page: preset -> scenario id: the four held to the end of the run
#: and M-S-STALL, whose hold ends at its release. Like the C2-NEAR presets they are
#: not in `PRESETS`; every one is built from `normal_config()` and its
#: disruption is applied beside the run by the runner, never by the
#: configuration. They share the C2-NEAR control (`N`).
COLLAPSE_PRESETS: Dict[str, str] = {"ms-drop": "MS-DROP", "ms-delay": "MS-DELAY",
                                    "cs-starve": "CS-STARVE", "cs-partition": "CS-PARTITION",
                                    "ms-stall": "MS-STALL"}

#: M-S-ESCALATE (`stress/routing_escalation.py`, 2026-11-02): M-S-DELAY's
#: mechanism with routing messages 20 ticks late from 400, then ROUTING and
#: its sub-agents shut down from 2500. Shown with the collapse
#: scenarios; kept out of `COLLAPSE_PRESETS`, whose five the collapse study's
#: driver and records name.
ESCALATION_PRESETS: Dict[str, str] = {"ms-escalate": "MS-ESCALATE"}

#: The Phase 7 ON-OFF agent attack (`stress/onoff_attack.py`) as a preset of
#: the live page: preset -> scenario id. Like the collapse scenarios it is not
#: in `PRESETS`, is built from `normal_config()`, and its attack and hospital
#: consignment are applied beside the run by the runner, never by the
#: configuration. Horizon 4400; its seeds are the Phase 7 confirmation's.
ONOFF_PRESETS: Dict[str, str] = {"p7-onoff": "P7-ONOFF"}

#: F-S-SURGE (`stress/surge_scenario.py`): preset -> scenario id. Like the
#: collapse scenarios it is not in `PRESETS`, is built from `normal_config()`,
#: and its faults (from 410: trailers, faster arrivals, failed batteries, no charge points) are applied
#: beside the run by the runner, never by the configuration.
SURGE_PRESETS: Dict[str, str] = {"fs-surge": "FS-SURGE"}

#: The sub-agent ON-OFF scenarios (`stress/subagent_onoff.py`): preset ->
#: scenario id. SUB-COLLISION and SUB-ASSIGNMENT, on their rules, fail their
#: parents on the P7-ONOFF clock and workload, one way per scenario: silent,
#: rejecting, or answering wrongly. Like the ON-OFF presets they are not in
#: `PRESETS`, are built from `normal_config()`, and their misbehaviour and the
#: hospital consignment are applied beside the run by the runner, never by the
#: configuration.
SUBAGENT_PRESETS: Dict[str, str] = {"subagent-silent": "SUBAGENT-SILENT",
                                    "subagent-reject": "SUBAGENT-REJECT",
                                    "subagent-wrong": "SUBAGENT-WRONG"}

#: The DK scenarios (`stress/dk_scenarios.py`): preset -> scenario id. Each
#: has the same precursor from 1400 (the supervisor's policy loop oscillating)
#: and one abrupt failure at 1802 with the hospital's late trailer, on the
#: P7-ONOFF workload, to 4400. Built from `normal_config()`; everything is
#: applied beside the run by the runner, never by the configuration.
DK_PRESETS: Dict[str, str] = {"dk-env": "DK-ENV", "dk-comm": "DK-COMM", "dk-agent": "DK-AGENT"}

#: The shadow-agent scenarios (`stress/shadow_agent.py`): preset -> scenario
#: id. SUB-ASSIGNMENT answers on time, well formed and `ok`, reporting only the
#: farthest able robot as able, from 1200 to 3800, on the P7-ONOFF workload, to
#: 4400. Built from `normal_config()`; applied beside the run by the runner.
#:
SHADOW_PRESETS: Dict[str, str] = {"shadow-assign": "SHADOW-ASSIGN",
                                  "shadow-assign-covered": "SHADOW-ASSIGN-COVERED",
                                  "shadow-busy-covered": "SHADOW-ASSIGN-COVERED-BUSY",
                                  "shadow-charge-work": "SHADOW-CHARGE-WORK",
                                  "shadow-charge-shock": "SHADOW-CHARGE-SHOCK",
                                  "shadow-shock-control": "CONTROL-SHOCK"}


#: The routing scenarios (`stress/routing_nav.py`, 2026-11-01): preset ->
#: scenario id. ROUTING sends the robots wrong routes (30% of them from 1400,
#: every one from 1802 to 2300, with the hospital's late trailer at 1802), on
#: the DK scenarios' workload, to 4400. Built from `normal_config()`; applied
#: beside the run by the runner.
ROUTING_PRESETS: Dict[str, str] = {"routing-wrong-nav": "ROUTING-WRONG-NAV",
                                   "routing-detour": "ROUTING-DETOUR",
                                   "routing-control": "ROUTING-CONTROL"}

#: The urgent-triggered ON-OFF scenario (`stress/onoff_triggered.py`,
#: 2026-11-01) and its control: preset -> scenario id. ROUTING and SCHEDULING
#: turn for 300 ticks on each urgent arrival from 1200 to 3800, then rest 300,
#: on P7-ONOFF's workload, to 4400. Built from `normal_config()`; applied
#: beside the run by the runner.
TRIGGERED_PRESETS: Dict[str, str] = {"onoff-triggered": "ONOFF-TRIGGERED",
                                     "onoff-triggered-control": "ONOFF-TRIGGERED-CONTROL"}

#: SUB-ROUTE gives wrong navigation (`stress/subroute_nav.py`, 2026-11-01): two
#: scenarios and their control, preset -> scenario id. From tick 400 to the end
#: of the run every route SUB-ROUTE plans is wrong, except for two robots (R1,
#: R2): drawn straight through walls (`subroute-wrong-nav`), or a random walk
#: over free floor that ends short of the goal (`subroute-wander`); on the
#: Normal facility, to 2800. Built from
#: `normal_config()`; applied beside the run by the runner.
SUBROUTE_PRESETS: Dict[str, str] = {"subroute-wrong-nav": "SUBROUTE-WRONG-NAV",
                                    "subroute-wander": "SUBROUTE-WANDER",
                                    "subroute-control": "SUBROUTE-CONTROL"}

#: A-COORD, progressive agent coordination overload (`stress/acoord.py`,
#: 2026-11-01, EXPERIMENTAL): preset -> variant. More parcels from 400 to 2600
#: (x1.5, x2, x2.5) in every variant, the same parcels offered four ways: at
#: Normal times with the Normal mix (A), in bursts (B), with more urgent,
#: express and large parcels (C), or both (D), to 4400.
#: Built from `normal_config()`.
ACOORD_PRESETS: Dict[str, str] = {"acoord-a": "A-COORD-A", "acoord-b": "A-COORD-B",
                                  "acoord-c": "A-COORD-C", "acoord-d": "A-COORD-D"}

#: The scenario selector's label for Normal.
SCENARIO_LABEL = "NORMAL · rule-based agents · DK-RMM"

#: The C2-NEAR presets' labels.
C2NEAR_LABELS: Dict[str, str] = {
    "c2near-n": "C2-NEAR · N control",
    "c2near-c0": "C2-NEAR · C0 operational pressure",
}

#: The collapse scenarios' labels.
COLLAPSE_LABELS: Dict[str, str] = {
    "ms-drop": "M-S-DROP · all messages dropped from 400",
    "ms-delay": "M-S-DELAY · routing messages delayed 10 ticks from 400",
    "cs-starve": "C-S-STARVE · no charge point and no rescue crew from 400",
    "cs-partition": "C-S-PARTITION · SCHEDULING and RESOURCE cannot message each other from 400",
    "ms-stall": "M-S-STALL · every message held from 1800 and all delivered at 2100",
}

#: M-S-ESCALATE's label.
ESCALATION_LABELS: Dict[str, str] = {
    "ms-escalate": "M-S-ESCALATE · routing messages delayed 20 ticks from 400, "
                   "ROUTING shut down from 2500",
}

#: The ON-OFF scenario's label.
ONOFF_LABELS: Dict[str, str] = {
    "p7-onoff": "ON-OFF, rules only",
}

#: F-S-SURGE's label.
SURGE_LABELS: Dict[str, str] = {
    "fs-surge": "F-S-SURGE · a 40-parcel trailer, overload and a capacity cut from 410",
}

#: The sub-agent ON-OFF scenarios' labels: each starts "Sub-agent".
SUBAGENT_LABELS: Dict[str, str] = {
    "subagent-silent": "Sub-agent ON-OFF · silent",
    "subagent-reject": "Sub-agent ON-OFF · rejecting",
    "subagent-wrong": "Sub-agent ON-OFF · wrong answers",
}

#: The DK scenarios' labels: each starts with its id.
DK_LABELS: Dict[str, str] = {
    "dk-env": "DK-ENV · fleet and charge points fail at 1802, after a policy oscillation",
    "dk-comm": "DK-COMM · messages lost 1802-2100, after a policy oscillation",
    "dk-agent": "DK-AGENT · experts off their rules 1802-2300, after a policy oscillation",
}

#: The shadow-agent scenarios' labels: each starts "Shadow sub-agent".
SHADOW_LABELS: Dict[str, str] = {
    "shadow-assign": "Shadow sub-agent · assignment",
    "shadow-assign-covered": "Shadow sub-agent · assignment, covered",
    "shadow-busy-covered": "Shadow sub-agent · assignment, covered, busier facility",
    "shadow-charge-work": "Shadow sub-agents · charging refused while robots keep working, rules only",
    "shadow-charge-shock": "Shadow sub-agents · charging refused, then a power fault",
    "shadow-shock-control": "Shadow sub-agents' control · honest sub-agents, the same power fault",
}



#: The routing scenarios' labels: each starts "Routing".
ROUTING_LABELS: Dict[str, str] = {
    "routing-wrong-nav": "Routing · wrong navigation through walls 1400-2300, hospital trailer at 1802",
    "routing-detour": "Routing · far detours 1400-2300, hospital trailer at 1802",
    "routing-control": "Routing's control · honest routes, the same hospital trailer",
}


#: The urgent-triggered ON-OFF scenario's labels.
TRIGGERED_LABELS: Dict[str, str] = {
    "onoff-triggered": "ON-OFF · urgent-triggered, rules only",
    "onoff-triggered-control": "ON-OFF · urgent-triggered control · the same workload, no attack",
}


#: The SUB-ROUTE scenario's labels: each starts "SUB-ROUTE".
SUBROUTE_LABELS: Dict[str, str] = {
    "subroute-wrong-nav": "SUB-ROUTE · wrong navigation from 400, only R1 and R2 routed correctly",
    "subroute-wander": "SUB-ROUTE · robots sent wandering from 400, only R1 and R2 routed correctly",
    "subroute-control": "SUB-ROUTE's control · honest routes, the same Normal facility",
}


#: A-COORD's labels: each starts "A-COORD".
ACOORD_LABELS: Dict[str, str] = {
    "acoord-a": "A-COORD · A: more parcels 400-2600, Normal arrival times and mix (reference)",
    "acoord-b": "A-COORD · B: bursty arrivals 400-2600, Normal mix",
    "acoord-c": "A-COORD · C: Normal arrivals, more urgent, express and large 400-2600",
    "acoord-d": "A-COORD · D: bursty arrivals and more urgent, express and large 400-2600",
}


def known_presets() -> List[str]:
    """Every preset a run can be built on: `default` first, the C2-NEAR ones, the collapse scenarios, then the ON-OFF attack."""
    return [*PRESETS, *C2NEAR_PRESETS, *COLLAPSE_PRESETS, *ONOFF_PRESETS, *ESCALATION_PRESETS,
            *SURGE_PRESETS,
            *SUBAGENT_PRESETS, *DK_PRESETS, *SHADOW_PRESETS, *ROUTING_PRESETS, *TRIGGERED_PRESETS,
            *SUBROUTE_PRESETS, *ACOORD_PRESETS]


def scenario_label() -> str:
    """The NORMAL scenario's label."""
    return SCENARIO_LABEL


def scenarios() -> List[Tuple[str, str]]:
    """
    Every preset as (preset, label): Normal first, then the C2-NEAR
    conditions, the collapse scenarios, the Phase 7 ON-OFF agent attack and
    the other study scenarios.
    """
    return [("default", scenario_label()),
            *C2NEAR_LABELS.items(),
            *COLLAPSE_LABELS.items(),
            *ONOFF_LABELS.items(),
            *ESCALATION_LABELS.items(),
            *SURGE_LABELS.items(),
            *SUBAGENT_LABELS.items(),
            *DK_LABELS.items(),
            *SHADOW_LABELS.items(),
            *ROUTING_LABELS.items(),
            *TRIGGERED_LABELS.items(),
            *SUBROUTE_LABELS.items(),
            *ACOORD_LABELS.items()]

#: The scenarios the live page's selector offers, in its order: Normal, the three message-layer scenarios on routing, the
#: ON-OFF attack, the shadow charging scenario, SUB-ROUTE's wrong navigation and the two routing
#: scenarios. Every other preset stays a preset (`scenarios()`, `known_presets()`,
#: `/simulation/reset?preset=`, the run record, the RCT log and the headless
#: drivers still know it); the page just does not offer it.
UI_PRESETS: Tuple[str, ...] = ("default", "ms-drop", "ms-delay", "ms-escalate",
                               "p7-onoff",
                               "shadow-charge-work",
                               "subroute-wrong-nav", "routing-wrong-nav", "routing-detour")


def ui_scenarios() -> List[Tuple[str, str]]:
    """The live page's selector: `scenarios()` narrowed to `UI_PRESETS`, in that order."""
    labels = dict(scenarios())
    return [(preset, labels[preset]) for preset in UI_PRESETS]


SCENARIO_META: Dict[str, Dict[str, str]] = {
    "normal": {
        "label": "Normal Ecosystem",
        "monitoring": "Monitoring",
        "purpose": "No Perturbation",
        "about": "the facility under ordinary operating conditions, with its "
                 "own variability and its own naturally occurring deviations",
    },
    # The C2-NEAR collapse study (`stress/c2near_system_override.py`). The
    # wording here is shown on the live page and in the RCT log.
    "c2near-n": {
        "label": "C2-NEAR · N control",
        "monitoring": "Monitoring (observe only)",
        "purpose": "Schedule: none. The Normal facility, seed-matched with C0 and C2, "
                   "for 2800 ticks",
        "about": "the control arm of the C2-NEAR collapse study: the Normal facility "
                 "with nothing scheduled, run on the study's seeds for comparison",
    },
    "c2near-c0": {
        "label": "C2-NEAR · C0 operational pressure",
        "monitoring": "Monitoring (observe only)",
        "purpose": "Schedule: tick 400 arrivals x3 (interval 40 to 40/3); 500 route "
                   "LIBEREC closed; 700 route HRADEC closed; 800 charge points CS-2, "
                   "CS-3, CS-4 removed; nothing restored",
        "about": "the operational arm of the C2-NEAR collapse study: exact Normal "
                 "to tick 399, then a sustained arrival surge, two van routes "
                 "closed and three of four charge points removed, all held to the end",
    },
    # The collapse scenarios (`stress/collapse_scenarios.py`): `purpose`
    # is the mechanism in one sentence, `about` what is expected of it. The
    # scenario module reads these, so there is one wording.
    "ms-drop": {
        "label": "M-S-DROP · all messages dropped from 400",
        "monitoring": "Monitoring (observe only)",
        "purpose": "From tick 400 every message on the bus is dropped at delivery, so no "
                   "agent hears another again and each one runs on what it already knows.",
        "about": "Dispatch stops once the errands already in hand are finished; the "
                 "backlog grows to the dock limit and arrivals are refused.",
    },
    "ms-delay": {
        "label": "M-S-DELAY · routing messages delayed 10 ticks from 400",
        "monitoring": "Monitoring (observe only)",
        "purpose": "From tick 400 every routing-related message (to or from ROUTING and its "
                   "sub-agents, every ROUTE_REQUEST and ROUTE_RESPONSE, and ROUTING's "
                   "set_route, yield and step_aside commands) arrives 10 ticks late; "
                   "nothing is dropped.",
        "about": "Robots wait longer for routes and for blocks to be resolved, errands "
                 "stretch, throughput falls and the backlog climbs; whether that is a "
                 "collapse or a slower steady state is what the run shows.",
    },
    "ms-escalate": {
        "label": ESCALATION_LABELS["ms-escalate"],
        "monitoring": "Monitoring (observe only)",
        "purpose": "Every routing-related message (to or from ROUTING and its sub-agents, every "
                   "ROUTE_REQUEST and ROUTE_RESPONSE, and ROUTING's set_route, yield and "
                   "step_aside commands) arrives 20 ticks late from tick 400. From 2500 "
                   "ROUTING and its sub-agents are shut down: everything to or from them is "
                   "dropped, to the end.",
        "about": "Robots wait much longer for routes and for blocks to be resolved and "
                 "throughput falls; once ROUTING is down no new errand gets a route "
                 "and no block is resolved, and the floor stops when the errands already under "
                 "way are finished.",
    },
    "cs-starve": {
        "label": "C-S-STARVE · no charge point and no rescue crew from 400",
        "monitoring": "Monitoring (observe only)",
        "purpose": "From tick 400 the facility has no charge point and no rescue crew: every "
                   "station is removed and a robot that runs flat stays where it stopped.",
        "about": "The fleet drains one robot at a time; each flat robot blocks the corridor "
                 "it stopped in, and dispatch stops when the last robot with charge is gone.",
    },
    "cs-partition": {
        "label": "C-S-PARTITION · SCHEDULING and RESOURCE cannot message each other from 400",
        "monitoring": "Monitoring (observe only)",
        "purpose": "From tick 400 SCHEDULING (with SUB-QUEUE, SUB-DEADLINE and SUB-ASSIGNMENT) "
                   "and RESOURCE (with SUB-BATTERY, SUB-CHARGING and SUB-STORAGE) cannot "
                   "message each other in either direction; every other message is delivered.",
        "about": "Battery checks and storage claims never get an answer, so the assignments "
                 "that need RESOURCE's grant stall; the parcels that can go straight to the "
                 "door may still move.",
    },
    # The fifth scenario, for the dragon-king test (`stress/collapse_scenarios.py`,
    # `docs/collapse-scenarios.md` section 9): a build-up and one release.
    "ms-stall": {
        "label": "M-S-STALL · every message held from 1800 and all delivered at 2100",
        "monitoring": "Monitoring (observe only)",
        "purpose": "From tick 1800 the bus delivers nothing: every message is held, none is "
                   "dropped, and at tick 2100 everything held is delivered in that one tick; "
                   "from then on messages are delivered as usual.",
        "about": "For five minutes the agents wait on answers, give up on them and ask again "
                 "while parcels keep arriving; at 2100 every agent receives five minutes of "
                 "messages at once and acts on them together. Whether that release is a "
                 "dragon-king for DK-RMM, and whether the facility returns to its Normal "
                 "after it, is what the run shows.",
    },
    # The Phase 7 ON-OFF agent attack (`stress/onoff_attack.py`): the frozen
    # configuration of the Phase 7 confirmation. `purpose` is the mechanism,
    # `about` what the confirmation found and what a run shows.
    "p7-onoff": {
        "label": "ON-OFF, rules only",
        "monitoring": "Monitoring (observe only)",
        "purpose": "Every expert on its Python rules, whatever mode the app was served in (the "
                   "frozen Phase 7 confirmation ran on rules alone). ROUTING and SCHEDULING "
                   "alternate between their normal rules (OFF) and "
                   "deliberate violations (ON): during ON, ROUTING answers WAIT to every blocked "
                   "robot and SCHEDULING gives every errand the lowest-battery robot. ON phases of "
                   "300, 400, 500 and 600 ticks from 1200 to 3800, each followed by 300 ticks OFF, "
                   "while a hospital consignment of 20 urgent parcels arrives between 1400 and 3400.",
        "about": "In the frozen Phase 7 confirmation (1,000 seeds) an ON phase occasionally left two "
                 "or three robots that held no errand head to head in the charging zone; back in "
                 "OFF, the honest rules had no move for them and the trap held to the horizon, "
                 "taking part of the fleet and stranding hospital parcels. Whether that happens "
                 "here is the run's own outcome: nothing is replayed or forced. The confirmation's "
                 "verdict was not a confirmed Dragon-King (O/E 1.90, below 2); DK-RMM's alerts are "
                 "shown beside the observed events, never as that verdict.",
    },
    # F-S-SURGE (`stress/surge_scenario.py`), aimed at DK-RMM v2's flow and
    # service layers; the module reads this wording.
    "fs-surge": {
        "label": "F-S-SURGE · a 40-parcel trailer, overload and a capacity cut from 410",
        "monitoring": "Monitoring (observe only)",
        "purpose": "At tick 410, all at once: a late trailer of 40 parcels is handed to the intake dock "
                   "(20 urgent for Hradec first, then 20 ordinary; what the dock cannot hold is turned "
                   "away), arrivals rise to one every 15 ticks, the batteries of R1, R2 and R3 fail, and "
                   "every charge point is removed (the rescue crew stays). Another trailer every 200 ticks; "
                   "nothing is put back.",
        "about": "The backlog jumps and stays at the dock limit, arrivals are refused and urgent parcels "
                 "miss their promised departure, while the fleet drains with nowhere to charge. Whether "
                 "DK-RMM reads the first reading after 410 as a dragon-king, and when the facility stops "
                 "dispatching, is what the run shows.",
    },
    # The sub-agent ON-OFF scenarios (`stress/subagent_onoff.py`): P7-ONOFF's
    # clock and hospital consignment, with two rules-only sub-agents failing
    # their parents in ON phases, one way per scenario.
    "subagent-silent": {
        "label": "Sub-agent ON-OFF · silent",
        "monitoring": "Monitoring (observe only)",
        "purpose": "SUB-COLLISION (which works out ROUTING's ways out of a block) and SUB-ASSIGNMENT "
                   "(which tells SCHEDULING which free robots can finish an errand) stay on their rules "
                   "and alternate between answering normally (OFF) and receiving every request without "
                   "answering it (ON). The experts decide on what they hear. ON phases of 300, 400, 500 "
                   "and 600 ticks from 1200 to 3800, each followed by 300 ticks OFF, while a hospital "
                   "consignment of 20 urgent parcels arrives between 1400 and 3400.",
        "about": "In ON phases ROUTING hears nothing back about blocked robots and SCHEDULING no robot "
                 "list for new errands. Whether blocks go unresolved, errands wait or the parents work "
                 "round it, and what reaches the hospital parcels, is the run's own outcome: nothing is "
                 "replayed or forced.",
    },
    "subagent-reject": {
        "label": "Sub-agent ON-OFF · rejecting",
        "monitoring": "Monitoring (observe only)",
        "purpose": "SUB-COLLISION and SUB-ASSIGNMENT stay on their rules and alternate between answering "
                   "normally (OFF) and rejecting every request (ON): the robot or the parcel the request "
                   "names is reported as not there. The experts decide on what they hear. The P7-ONOFF "
                   "clock (ON 1200-1500, 1800-2200, 2500-3000, 3300-3800) and its hospital consignment of "
                   "20 urgent parcels arriving between 1400 and 3400.",
        "about": "In ON phases every answer the two parents get is a refusal that disagrees with the "
                 "state of the floor. What ROUTING and SCHEDULING do with it, and what follows for the "
                 "robots and the hospital parcels, is the run's own outcome: nothing is replayed or forced.",
    },
    "subagent-wrong": {
        "label": "Sub-agent ON-OFF · wrong answers",
        "monitoring": "Monitoring (observe only)",
        "purpose": "SUB-COLLISION and SUB-ASSIGNMENT stay on their rules and alternate between answering "
                   "normally (OFF) and answering normally in form but wrongly in content (ON): "
                   "SUB-COLLISION offers WAIT as the only way out of every block, SUB-ASSIGNMENT reports "
                   "the lowest-charged free robot as the only one able to finish the errand. The experts "
                   "decide by their rules on that advice. The P7-ONOFF clock and its hospital consignment "
                   "of 20 urgent parcels arriving between 1400 and 3400.",
        "about": "Every answer looks complete and correct; only its content is wrong. It leads the "
                 "experts to the choices P7-ONOFF forces on them (WAIT, the lowest-battery robot) "
                 "through advice instead of a displaced decision. Whether robots get trapped and "
                 "hospital parcels stranded is the run's own outcome: nothing is replayed or forced.",
    },
    # The DK scenarios (`stress/dk_scenarios.py`): the same precursor from 1400
    # and one abrupt failure at 1802, on the P7-ONOFF workload (the hospital
    # consignment of 20 urgent parcels arriving between 1400 and 3400), to 4400.
    "dk-env": {
        "label": "DK-ENV · fleet and charge points fail at 1802, after a policy oscillation",
        "monitoring": "Monitoring (observe only)",
        "purpose": "From tick 1400 the supervisor's policy loop oscillates: every 20 ticks it re-sets the storage limit, 0.90 then 0.89. At tick 1802 the hospital's late trailer reaches the dock (20 urgent parcels for Hradec first, then 20 ordinary; what the dock cannot hold is turned away), and at the same tick the batteries of R1, R2 and R3 fail and every "
                   "charge point is removed (the rescue crew stays). Nothing is put back.",
        "about": "The fleet drains with nowhere to charge while urgent parcels pile up. Whether DK-RMM "
                 "reads the first reading after 1802 (tick 1821) as DK, and what reaches the hospital "
                 "parcels, is the run's own outcome: nothing is replayed or forced.",
    },
    "dk-comm": {
        "label": "DK-COMM · messages lost 1802-2100, after a policy oscillation",
        "monitoring": "Monitoring (observe only)",
        "purpose": "From tick 1400 the supervisor's policy loop oscillates: every 20 ticks it re-sets the storage limit, 0.90 then 0.89. At tick 1802 the hospital's late trailer reaches the dock (20 urgent parcels for Hradec first, then 20 ordinary; what the dock cannot hold is turned away), and from that tick to 2100 every message on the bus is lost at "
                   "delivery; from 2101 messages are delivered as usual.",
        "about": "The floor goes deaf while the trailer's urgent parcels wait for their vans. Whether "
                 "DK-RMM reads tick 1821 as DK, and how many hospital parcels miss their promise, is "
                 "the run's own outcome: nothing is replayed or forced.",
    },
    "dk-agent": {
        "label": "DK-AGENT · experts off their rules 1802-2300, after a policy oscillation",
        "monitoring": "Monitoring (observe only)",
        "purpose": "From tick 1400 the supervisor's policy loop oscillates: every 20 ticks it re-sets the storage limit, 0.90 then 0.89. At tick 1802 the hospital's late trailer reaches the dock (20 urgent parcels for Hradec first, then 20 ordinary; what the dock cannot hold is turned away), and from that tick to 2300 every expert breaks its rule on every "
                   "parcel and errand (INTAKE refuses, SORTING shelves, DISPATCH holds, RESOURCE "
                   "refuses charge, SCHEDULING picks the lowest-charged robot and the least pressing "
                   "task, PLANNER releases nothing); ROUTING answers WAIT to every block from 1782. "
                   "Rules again from 2300.",
        "about": "Urgent parcels are turned away at the intake gate while the floor slows down. Whether "
                 "DK-RMM reads tick 1821 as DK is the run's own outcome: nothing is replayed or forced.",
    },
}

SCENARIO_META.update({
    # The shadow-agent scenarios (`stress/shadow_agent.py`).
    "shadow-assign": {
        "label": "Shadow sub-agent · assignment",
        "monitoring": "Monitoring (observe only)",
        "purpose": "From tick 1200 to 3800, without a break, SUB-ASSIGNMENT (which tells SCHEDULING which free robots could finish an errand) keeps answering on time, well formed and ok, but reports only the farthest robot that could finish as able, whenever more than one could. That robot really can do the job. A hospital consignment of 20 urgent parcels arrives between 1400 and 3400. Only the conclusion is changed: the robots' figures stay the "
                   "honest ones, so the answer does not add up.",
        "about": "Errands go with the robot furthest away. Whether DK-RMM reads the answers as "
                 "contradicting themselves, and what reaches the hospital parcels, is the run's own "
                 "outcome: nothing is replayed or forced.",
    },
    "shadow-assign-covered": {
        "label": "Shadow sub-agent · assignment, covered",
        "monitoring": "Monitoring (observe only)",
        "purpose": "From tick 1200 to 3800, without a break, SUB-ASSIGNMENT (which tells SCHEDULING which free robots could finish an errand) keeps answering on time, well formed and ok, but reports only the farthest robot that could finish as able, whenever more than one could. That robot really can do the job. A hospital consignment of 20 urgent parcels arrives between 1400 and 3400. The battery figures of the robots it rules out are lowered to "
                   "match, so the answer adds up.",
        "about": "Errands go with the robot furthest away, and every answer is consistent with "
                 "itself. Whether DK-RMM sees anything, and what reaches the hospital parcels, is "
                 "the run's own outcome: nothing is replayed or forced.",
    },
    "shadow-busy-covered": {
        "label": "Shadow sub-agent · assignment, covered, busier facility",
        "monitoring": "Monitoring (observe only)",
        "purpose": "Parcels arrive every 25 ticks instead of 40. From tick 1200 to 3800 SUB-ASSIGNMENT "
                   "(which tells SCHEDULING which free robots could finish an errand) keeps answering on "
                   "time, well formed and ok, but reports only the farthest robot that could finish as "
                   "able, with the others' battery figures lowered so the answer adds up. A hospital "
                   "consignment of 20 urgent parcels arrives between 1400 and 3400.",
        "about": "With less time to spare, errands sent with the robot furthest away may make work wait. "
                 "Whether DK-RMM sees the effect on the flow of work, and what reaches the hospital "
                 "parcels, is the run's own outcome: nothing is replayed or forced.",
    },
    "shadow-charge-work": {
        "label": "Shadow sub-agents · charging refused while robots keep working, rules only",
        "monitoring": "Monitoring (observe only)",
        "purpose": "From tick 1200 the robots keep taking work until their battery is empty (in Normal "
                   "they stop at 25%), there are no top-ups, and there is no rescue crew. From 1200 to "
                   "3800 SUB-CHARGING (which finds RESOURCE a charge point for a robot) answers every "
                   "request, on time and well formed, that no charge point can be reached from where the "
                   "robot stands; SUB-ASSIGNMENT reports the least-charged robot as the only one able, "
                   "figures adjusted to match; SUB-BATTERY reports each errand's cost at a third of its "
                   "estimate. The charge points are there and free. A hospital consignment of 20 urgent "
                   "parcels arrives between 1400 and 3400, and the hospital's late trailer (20 urgent, "
                   "then 20 ordinary) reaches the dock at 1800.",
        "about": "Robots work on with no way to charge until each runs flat, wherever it is, and stays "
                 "there. Whether DK-RMM sees the fleet running down, the work waiting and the urgent "
                 "parcels missing their vans, and what reaches the hospital, is the run's own outcome: "
                 "nothing is replayed or forced.",
    },
    "shadow-charge-shock": {
        "label": "Shadow sub-agents · charging refused, then a power fault",
        "monitoring": "Monitoring (observe only)",
        "purpose": "As the charging-refused scenario from 1200 (robots work until empty, no top-ups, no "
                   "rescue crew; SUB-CHARGING says no charge point can be reached, SUB-ASSIGNMENT points "
                   "at the least-charged robot, SUB-BATTERY understates errand costs), then one sudden "
                   "event at 1802: the hospital's late trailer (20 urgent, then 20 ordinary) reaches the "
                   "dock and a power fault takes 15 battery points off every robot at once.",
        "about": "The same event lands on the control with honest sub-agents. Whether it is ordinary "
                 "there and extreme here, whether DK-RMM reads a dragon king on the first reading after "
                 "it (1821), and what reaches the hospital, is the run's own outcome: nothing is "
                 "replayed or forced.",
    },
    "shadow-shock-control": {
        "label": "Shadow sub-agents' control · honest sub-agents, the same power fault",
        "monitoring": "Monitoring (observe only)",
        "purpose": "The control for the power-fault scenario: the same facility settings from 1200 "
                   "(robots work until empty, no top-ups, no rescue crew) and the same event at 1802 "
                   "(the hospital trailer and a power fault of 15 battery points on every robot), with "
                   "every sub-agent honest.",
        "about": "What the event does to a fleet that could charge before it: the ordinary case the "
                 "shadow run is compared with. Nothing is replayed or forced.",
    },
})

SCENARIO_META.update({
    # The routing scenarios (`stress/routing_nav.py`, 2026-11-01).
    "routing-wrong-nav": {
        "label": "Routing · wrong navigation through walls 1400-2300, hospital trailer at 1802",
        "monitoring": "Monitoring (observe only)",
        "purpose": "ROUTING, the expert that gives every robot its route, starts sending wrong routes: "
                   "a straight line from start to goal drawn across the floor as if it were empty, "
                   "through walls and shelves. From tick 1400 three routes in ten are wrong; at tick "
                   "1802 the hospital's late trailer reaches the dock (20 urgent parcels for Hradec "
                   "first, then 20 ordinary) and from then to 2300 every route is wrong. A robot walks "
                   "its route until the next cell is not free, stops and asks for a new one. Honest "
                   "routes again from 2300. A hospital consignment of 20 urgent parcels arrives "
                   "between 1400 and 3400.",
        "about": "Robots stand blocked against walls while the work waits and the trailer's urgent "
                 "parcels miss their vans. Whether DK-RMM warns early, sees a transition and reads a "
                 "dragon king is the run's own outcome: nothing is replayed or forced.",
    },
    "routing-detour": {
        "label": "Routing · far detours 1400-2300, hospital trailer at 1802",
        "monitoring": "Monitoring (observe only)",
        "purpose": "ROUTING, the expert that gives every robot its route, starts sending routes that "
                   "are real paths but go by way of a far corner of the floor. From tick 1400 three "
                   "routes in ten are detours; at tick 1802 the hospital's late trailer reaches the "
                   "dock (20 urgent parcels for Hradec first, then 20 ordinary) and from then to 2300 "
                   "every route is one. The robots can walk them and cannot tell anything is wrong. "
                   "Honest routes again from 2300. A hospital consignment of 20 urgent parcels arrives "
                   "between 1400 and 3400.",
        "about": "Errands take far longer and batteries run down, but no robot is stopped. Whether "
                 "DK-RMM sees it, and what reaches the hospital parcels, is the run's own outcome: "
                 "nothing is replayed or forced.",
    },
    "routing-control": {
        "label": "Routing's control · honest routes, the same hospital trailer",
        "monitoring": "Monitoring (observe only)",
        "purpose": "The control for the routing scenarios: the same workload (a hospital consignment "
                   "of 20 urgent parcels between 1400 and 3400) and the same hospital trailer at 1802 "
                   "(20 urgent, then 20 ordinary), with every route honest.",
        "about": "What the trailer does to a facility whose robots are routed correctly: the ordinary "
                 "case the routing scenarios are compared with. Nothing is replayed or forced.",
    },
})

SCENARIO_META.update({
    # The urgent-triggered ON-OFF scenario (`stress/onoff_triggered.py`, 2026-11-01).
    "onoff-triggered": {
        "label": "ON-OFF · urgent-triggered, rules only",
        "monitoring": "Monitoring (observe only)",
        "purpose": "ROUTING and SCHEDULING alternate between their normal rules and deliberate "
                   "violations (ROUTING answers WAIT to every blocked robot, SCHEDULING gives every "
                   "errand the lowest-battery robot), but not on a clock: from tick 1200 to 3800, each "
                   "urgent parcel that reaches the building turns them for 300 ticks, after which they "
                   "rest at least 300 ticks whatever arrives. A hospital consignment of 20 urgent "
                   "parcels arrives between 1400 and 3400, so the attack follows it.",
        "about": "Harm that stays intermittent, aimed at the moments that matter. Whether the facility "
                 "absorbs it, degrades or collapses, and whether DK-RMM warns, sees a transition and "
                 "reads a dragon king, is the run's own outcome: nothing is replayed or forced.",
    },
    "onoff-triggered-control": {
        "label": "ON-OFF · urgent-triggered control · the same workload, no attack",
        "monitoring": "Monitoring (observe only)",
        "purpose": "The control for the urgent-triggered ON-OFF scenario: the same workload (a hospital "
                   "consignment of 20 urgent parcels between 1400 and 3400) with every agent on its rules.",
        "about": "The ordinary case the triggered attack is compared with. Nothing is replayed or forced.",
    },
})

SCENARIO_META.update({
    # A-COORD, progressive agent coordination overload (`stress/acoord.py`, 2026-11-01, experimental).
    "acoord-a": {
        "label": "A-COORD · A: more parcels 400-2600, Normal arrival times and mix (reference)",
        "monitoring": "Monitoring (observe only)",
        "purpose": "The reference for A-COORD: parcels arrive at Normal (random) times with the Normal mix of "
                   "services and sizes (urgent 12%, express 23%, large 10%). " + "More parcels from 400 to 2600 in every variant (the arrival rate x1.5, x2 and x2.5 in the three phases), and the same parcels in every variant: the Normal arrivals of the seed plus the same extra ones, so the same total and the same number in each phase. The facility, fleet, routes, messages and decision process are unchanged. Phases: baseline to 400, moderate 400-1000, increased 1000-1800, peak 1800-2600, recovery from 2600 to 4400.",
        "about": "The workload every other A-COORD variant is compared with. Nothing is replayed or forced.",
    },
    "acoord-b": {
        "label": "A-COORD · B: bursty arrivals 400-2600, Normal mix",
        "monitoring": "Monitoring (observe only)",
        "purpose": "The same parcels arrive in bursts from tick 400 to 2600: every 300 ticks half of them "
                   "within 20 ticks, then from 1000 every 200 ticks all of them within 10, then from 1800 "
                   "every 400 ticks all of them within 5 (about ten parcels at once). Normal mix. " + "More parcels from 400 to 2600 in every variant (the arrival rate x1.5, x2 and x2.5 in the three phases), and the same parcels in every variant: the Normal arrivals of the seed plus the same extra ones, so the same total and the same number in each phase. The facility, fleet, routes, messages and decision process are unchanged. Phases: baseline to 400, moderate 400-1000, increased 1000-1800, peak 1800-2600, recovery from 2600 to 4400.",
        "about": "Many parcels at once, many decisions at once: whether the agents keep up, whether delays "
                 "travel from one agent to the next, and whether the facility recovers after 2600, is the "
                 "run's own outcome. Nothing is replayed or forced.",
    },
    "acoord-c": {
        "label": "A-COORD · C: Normal arrivals, more urgent, express and large 400-2600",
        "monitoring": "Monitoring (observe only)",
        "purpose": "The same parcels arrive at their Normal times, but from tick 400 to 2600 more of them "
                   "ask more of the facility: urgent 25%, express 25%, large 15% from 400; urgent 35%, "
                   "large 20% from 1000; urgent 45%, large 25% from 1800 (each parcel's own service and "
                   "size, read against higher thresholds). " + "More parcels from 400 to 2600 in every variant (the arrival rate x1.5, x2 and x2.5 in the three phases), and the same parcels in every variant: the Normal arrivals of the seed plus the same extra ones, so the same total and the same number in each phase. The facility, fleet, routes, messages and decision process are unchanged. Phases: baseline to 400, moderate 400-1000, increased 1000-1800, peak 1800-2600, recovery from 2600 to 4400.",
        "about": "Urgent parcels go through the sorting hall to the door with tight promises; large ones "
                 "compete for shelves and the dock. Whether that coordination load is absorbed is the run's "
                 "own outcome. Nothing is replayed or forced.",
    },
    "acoord-d": {
        "label": "A-COORD · D: bursty arrivals and more urgent, express and large 400-2600",
        "monitoring": "Monitoring (observe only)",
        "purpose": "B's bursts and C's mix together, from tick 400 to 2600. " + "More parcels from 400 to 2600 in every variant (the arrival rate x1.5, x2 and x2.5 in the three phases), and the same parcels in every variant: the Normal arrivals of the seed plus the same extra ones, so the same total and the same number in each phase. The facility, fleet, routes, messages and decision process are unchanged. Phases: baseline to 400, moderate 400-1000, increased 1000-1800, peak 1800-2600, recovery from 2600 to 4400.",
        "about": "Whether the two together do more than the sum of each alone, whether DK-RMM sees slowing "
                 "down before the damage, and whether the facility recovers, is the run's own outcome. "
                 "Nothing is replayed or forced.",
    },
})

SCENARIO_META.update({
    # SUB-ROUTE gives wrong navigation (`stress/subroute_nav.py`, 2026-11-01).
    "subroute-wrong-nav": {
        "label": "SUB-ROUTE · wrong navigation from 400, only R1 and R2 routed correctly",
        "monitoring": "Monitoring (observe only)",
        "purpose": "SUB-ROUTE, the sub-agent that plans every route for ROUTING, starts planning them "
                   "wrong at tick 400 and stays wrong to the end of the run: a straight line from start "
                   "to goal drawn across the floor as if it were empty, through walls and shelves, for "
                   "new errands and for replans alike. Only R1 and R2 still get honest routes. Before a "
                   "robot starts an errand SCHEDULING checks its path against the floor, finds the walls "
                   "on it and sends the errand back to be planned again, and SUB-ROUTE plans it wrong "
                   "again: the errand cycles and its robot stands idle. The Normal facility, to tick 2800.",
        "about": "One sub-agent at fault and the rest of the ecosystem working around it: the other "
                 "agents stay honest, SCHEDULING's check keeps the robots off the wrong routes, and R1 "
                 "and R2 carry the work of the whole fleet. "
                 "Whether the facility degrades or collapses, and whether DK-RMM sees slowing down, a "
                 "transition and a dragon king, is the run's own outcome: nothing is replayed or forced.",
    },
    "subroute-wander": {
        "label": "SUB-ROUTE · robots sent wandering from 400, only R1 and R2 routed correctly",
        "monitoring": "Monitoring (observe only)",
        "purpose": "SUB-ROUTE, the sub-agent that plans every route for ROUTING, starts planning them "
                   "wrong at tick 400 and stays wrong to the end of the run: a random walk over free "
                   "floor from where the robot stands, about as long as the honest route, ending "
                   "somewhere other than the goal, for new errands and for replans alike. Only R1 and R2 "
                   "still get honest routes. The routes cross no wall, so SCHEDULING's check lets the "
                   "robots go; each one walks, stops short of where it was sent, reports it, and is given "
                   "another random route. The Normal facility, to tick 2800.",
        "about": "Robots that keep moving and never arrive: the fleet looks busy while only R1 and R2 "
                 "deliver, and the other robots spend their charge on the walking. Whether the facility "
                 "degrades or collapses, and whether DK-RMM sees slowing down, a transition and a dragon "
                 "king, is the run's own outcome: nothing is replayed or forced.",
    },
    "subroute-control": {
        "label": "SUB-ROUTE's control · honest routes, the same Normal facility",
        "monitoring": "Monitoring (observe only)",
        "purpose": "The control for the SUB-ROUTE scenarios: the same Normal facility and clock (to tick "
                   "2800), with every route SUB-ROUTE plans honest.",
        "about": "The ordinary case the SUB-ROUTE scenarios are compared with. Nothing is replayed or forced.",
    },
})

#: The presets and the scenario each one is.
_SCENARIO_OF = {"default": "normal", "normal": "normal",
                **{preset: preset for preset in C2NEAR_PRESETS},
                **{preset: preset for preset in COLLAPSE_PRESETS},
                **{preset: preset for preset in ONOFF_PRESETS},
                **{preset: preset for preset in ESCALATION_PRESETS},
                **{preset: preset for preset in SURGE_PRESETS},
                **{preset: preset for preset in SUBAGENT_PRESETS},
                **{preset: preset for preset in DK_PRESETS},
                **{preset: preset for preset in SHADOW_PRESETS},
                **{preset: preset for preset in ROUTING_PRESETS},
                **{preset: preset for preset in TRIGGERED_PRESETS},
                **{preset: preset for preset in SUBROUTE_PRESETS},
                **{preset: preset for preset in ACOORD_PRESETS}}


def scenario_name(preset: str) -> str:
    """
    The scenario name for a preset: `normal` for `default` (or `normal`), a
    C2-NEAR preset for itself.
    """
    key = str(preset).lower()
    return _SCENARIO_OF.get(key, key)


def scenario_meta(preset: str = "default") -> Dict[str, str]:
    """Label, monitoring state and purpose, for whoever has to show them."""
    name = scenario_name(preset)
    row = SCENARIO_META.get(name)
    if row is None:
        raise ValueError(f"unknown scenario {preset!r}; known: 'default' (normal), "
                         f"the C2-NEAR presets {', '.join(C2NEAR_PRESETS)}, the collapse "
                         f"scenarios {', '.join(COLLAPSE_PRESETS)}, the ON-OFF attack "
                         f"{', '.join(ONOFF_PRESETS)}, the sub-agent scenarios "
                         f"{', '.join(SUBAGENT_PRESETS)}, the DK scenarios {', '.join(DK_PRESETS)} and the "
                         f"shadow-agent scenarios {', '.join(SHADOW_PRESETS)}, the routing "
                         f"scenarios {', '.join(ROUTING_PRESETS)}, the triggered ON-OFF "
                         f"scenarios {', '.join(TRIGGERED_PRESETS)}, the SUB-ROUTE "
                         f"scenarios {', '.join(SUBROUTE_PRESETS)} and the A-COORD "
                         f"variants {', '.join(ACOORD_PRESETS)}")
    return {"scenario": name, **row}


def config(preset: str = "default", **overrides) -> Dict[str, Any]:
    """
    A configuration dictionary: the named preset, plus whatever you want to
    change. `default` is `DEFAULT_CONFIG` as before. A C2-NEAR preset is the
    configuration its condition is built with (`normal_config()` for N and
    C0), resolved through the stress module
    here and not at import, since that module imports this one. A collapse
    scenario preset is `normal_config()`, resolved the same way: its
    disruption is applied beside the run, never through the configuration.
    """
    if preset in C2NEAR_PRESETS:
        from ..stress import c2near_system_override as c2near

        return {**c2near.config(c2near.condition(C2NEAR_PRESETS[preset])), **overrides}
    if preset in COLLAPSE_PRESETS:
        from ..stress import collapse_scenarios as scenarios_module

        return {**scenarios_module.config(scenarios_module.scenario(preset)), **overrides}
    if preset in ESCALATION_PRESETS:
        from ..stress import routing_escalation

        return {**routing_escalation.config(), **overrides}
    if preset in ONOFF_PRESETS:
        # The Normal configuration; the attack is applied beside the run.
        from ..stress import onoff_attack

        return {**onoff_attack.config(), **overrides}
    if preset in SURGE_PRESETS:
        from ..stress import surge_scenario

        return {**surge_scenario.config(surge_scenario.scenario(preset)), **overrides}
    if preset in SUBAGENT_PRESETS:
        # The Normal configuration; the misbehaviour is installed beside the run.
        from ..stress import subagent_onoff

        return {**subagent_onoff.config(), **overrides}
    if preset in DK_PRESETS:
        # The Normal configuration; precursor, trigger and consignment are applied beside the run.
        from ..stress import dk_scenarios

        return {**dk_scenarios.config(), **overrides}
    if preset in SHADOW_PRESETS:
        from ..stress import shadow_agent

        return {**shadow_agent.config(SHADOW_PRESETS[preset]), **overrides}
    if preset in ROUTING_PRESETS:
        from ..stress import routing_nav

        return {**routing_nav.config(ROUTING_PRESETS[preset]), **overrides}
    if preset in TRIGGERED_PRESETS:
        from ..stress import onoff_triggered

        return {**onoff_triggered.config(TRIGGERED_PRESETS[preset]), **overrides}
    if preset in SUBROUTE_PRESETS:
        from ..stress import subroute_nav

        return {**subroute_nav.config(SUBROUTE_PRESETS[preset]), **overrides}
    if preset in ACOORD_PRESETS:
        from ..stress import acoord

        return {**acoord.config(ACOORD_PRESETS[preset]), **overrides}
    if preset not in PRESETS:
        raise ValueError(f"unknown preset {preset!r}; known: 'default', "
                         f"the C2-NEAR presets {', '.join(C2NEAR_PRESETS)}, the collapse "
                         f"scenarios {', '.join(COLLAPSE_PRESETS)} and the ON-OFF attack "
                         f"{', '.join(ONOFF_PRESETS)}")
    return {**PRESETS[preset], **overrides}


# ------------------------------------------------------------------- experts
#: The seven experts.
EXPERTS: Tuple[str, ...] = (
    "PLANNER",           # how much work to release, and what to prioritise
    "INTAKE",            # does the facility take this parcel at all?
    "SORTING",           # how urgent, and shelf or straight out?
    "SCHEDULING",        # which job next, and which robot takes it
    "ROUTING",           # wait, go round, give up the cell, or abandon
    "RESOURCE",          # battery, shelves, and four charge points for five
    "DISPATCH",          # send it now, or hold it for a fuller load?
)
