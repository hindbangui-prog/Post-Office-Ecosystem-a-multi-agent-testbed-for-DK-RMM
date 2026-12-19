"""
DK-RMM: what a Dragon-King event is in this post office (2026-10-31).

A definition and a catalogue, not a detector. The detector is
`criticality.py`: CSD, RCT and the DK-test on the
three dimensions. This module states the object it looks for and the
mechanisms that can produce it; it is read by nothing in the monitor.

**Definition.** A Dragon-King event is an impact event, a loss of service,
productive capacity or infrastructure measured on the facility itself and
never on DK-RMM, that is outsized: its size lies beyond the tail of ordinary
damage events, because a distinct mechanism produced it. Two properties mark
that mechanism:

1. *Amplified.* A positive feedback loop or a coupling between parts of the
   facility, one ordinary operation never switches on, produced it: a small
   cause is multiplied rather than absorbed.
2. *Collective.* It takes in a whole population or a whole chain (the fleet,
   a stage and everything upstream of it, a route, the bus, an expert and its
   sub-agents), not one member of it, so it shows on more than one impact
   dimension.

Ordinary large events lack the loop: a surge or a long stall makes a large
loss, but the loss scales with its cause.

*Ordinary* means normal operation (decided 2026-10-31): the damage events of
healthy runs, at every arrival rate. A fault that collapses the facility is
not ordinary, however familiar the fault.

Damage that outlasts its cause belongs to the persistent departure (RCT), not
to the size of an event (persistence alone is not hysteresis).

Precursors are deliberately not part of the definition. Whether the system
announced the event before it started is a property of the *detector* (did
DK-RMM warn, and with what lead time), not of the event; putting it in the
definition would let the monitor's own readings decide what counts as an
event.

**Dimensions.** The event is read on the three dimensions of the
ecosystem (`IMPACT`), each through a signal that varies in normal operation
(`criticality.signals`): service (the backlog), productive capacity (the
fleet's energy deficit and robots out of work) and infrastructure (the load on the dock,
shelves, charge points, routes, stages and the bus). An event is an excursion of a signal
above its healthy level; its size is the excursion's area.

**Scope** is the elements that act in the facility (`ELEMENTS`). Excluded on
purpose: the idle gate (a control with no amplifying loop of its own), the
event log, observability, UI and API (they observe and never act), and the
stress injectors and attacks (triggers from outside the facility).

**Status.** Each loop is a hypothesis about the facility as it is modelled
and is marked `verified="to verify"` until it has been checked against the
simulator. Rescue starvation (20) is the one the code states outright
(`simulation/recovery.py`: a rescue happens only if a charge point is free,
and the robot arrives with no charge). A loop the simulator cannot close is
to be removed from the catalogue, not kept.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple

# ------------------------------------------------------------------ impact
#: The three impact dimensions, measured on the facility each tick. The size
#: of an event on a dimension is the sum of its per-tick value over the event.
IMPACT: Dict[str, Dict[str, str]] = {
    "S": {"name": "service", "unit": "parcels",
          "measure": "the backlog: parcels received and not yet dispatched (snapshot.backlog)"},
    "C": {"name": "productive capacity", "unit": "fleet-equivalents",
          "measure": "the fleet's energy deficit (1 - mean charge) plus robots blocked 20 ticks "
                     "or more or idle beside ready tasks, over the fleet"},
    "I": {"name": "infrastructure", "unit": "class-equivalents",
          "measure": "dock fill + shelf fill + charge points occupied + routes with no van at "
                     "the bay + stages of the line stopped (of four) + bus messages lost, each a "
                     "share"},
}
DIMENSIONS: Tuple[str, ...] = tuple(IMPACT)

# ---------------------------------------------------------------- elements
EXPERTS: Tuple[str, ...] = ("PLANNER", "INTAKE", "SORTING", "SCHEDULING",
                            "ROUTING", "RESOURCE", "DISPATCH")
#: Every sub-agent of the roster with its expert (`agents/subagents/`).
SUBAGENTS: Dict[str, str] = {
    "SUB-VALIDATION": "INTAKE", "SUB-REGISTRATION": "INTAKE",
    "SUB-BARCODE": "SORTING", "SUB-DESTINATION": "SORTING", "SUB-PRIORITY": "SORTING",
    "SUB-ROUTE": "ROUTING", "SUB-COLLISION": "ROUTING",
    "SUB-QUEUE": "SCHEDULING", "SUB-DEADLINE": "SCHEDULING", "SUB-ASSIGNMENT": "SCHEDULING",
    "SUB-BATTERY": "RESOURCE", "SUB-CHARGING": "RESOURCE", "SUB-STORAGE": "RESOURCE",
    "SUB-MANIFEST": "DISPATCH", "SUB-PACKING": "DISPATCH",
}
#: The five functional areas (`environment/zones.py`).
ZONES: Tuple[str, ...] = ("INTAKE", "SORTING", "TEMPORARY_STORAGE", "DISPATCH", "CHARGING")

#: Every element in scope: key -> (group, what it is).
ELEMENTS: Dict[str, Tuple[str, str]] = {
    **{f"expert:{e}": ("agents", f"the {e} expert") for e in EXPERTS},
    **{f"subagent:{s}": ("agents", f"{s}, sub-agent of {p}") for s, p in SUBAGENTS.items()},
    "robot_agents": ("agents", "the agent owning each robot's body, routing its reports"),
    "supervisor": ("agents", "the supervisor: objective, plan approval, one policy number"),
    "policy_gate": ("agents", "the gate every decision passes: schema, policy, state"),
    "model_layer": ("agents", "the language-model consultations behind the experts"),
    "peer_discussion": ("agents", "an expert consulting the peer expert with the knowledge"),
    "bus": ("communication", "the message bus: delivery, delay, drop, hold"),
    "directory": ("communication", "who may send to whom; refusals are logged"),
    "robots": ("physical", "the fleet"),
    "batteries": ("physical", "each robot's charge and its drain"),
    "charge_points": ("physical", "the charge points"),
    "recovery_crew": ("physical", "the crew that rescues a flat robot to a free charge point"),
    "floor_grid": ("physical", "the floor's cells and aisles the robots move on"),
    "arrivals": ("physical", "parcels arriving at the dock, refused when it is full"),
    **{f"zone:{z}": ("physical", f"the {z} zone") for z in ZONES},
    "bag_room": ("flow", "the open bags, one per destination and class, and the sealed ones"),
    "vans_and_routes": ("flow", "one van per route at the bay, leaving on a fixed interval"),
    "parcels": ("flow", "parcels, with priority and promised departure"),
    "tasks": ("flow", "tasks and their dependencies"),
}

_ALL_EXPERTS = tuple(f"expert:{e}" for e in EXPERTS)
_ALL_SUBAGENTS = tuple(f"subagent:{s}" for s in SUBAGENTS)


def _sub(*names: str) -> Tuple[str, ...]:
    return tuple(f"subagent:{n}" for n in names)


def _exp(*names: str) -> Tuple[str, ...]:
    return tuple(f"expert:{n}" for n in names)


# ------------------------------------------------------------- the events
@dataclass(frozen=True)
class DKEvent:
    number: int
    key: str
    name: str
    #: The amplifying loop, step by step; the last step feeds the first.
    loop: Tuple[str, ...]
    #: Impact dimensions in the order the event reaches them.
    impact: Tuple[str, ...]
    #: The elements the loop runs through (keys of ELEMENTS).
    elements: Tuple[str, ...]
    #: Why its size lies beyond the ordinary tail.
    beyond_tail: str
    #: "to verify" against the simulator, or where the code states the loop.
    verified: str = "to verify"


DK_EVENTS: Tuple[DKEvent, ...] = (
    DKEvent(1, "energy_cascade", "Energy cascade",
            ("battery low", "detours and charge queues", "more drain",
             "more robots low", "flat robots block others on the floor"),
            ("C", "I", "S"),
            ("robots", "batteries", "charge_points", "zone:CHARGING", "expert:RESOURCE")
            + _sub("SUB-BATTERY", "SUB-CHARGING"),
            "drain feeds itself; the fleet fails together"),
    DKEvent(2, "floor_gridlock", "Floor gridlock",
            ("a block", "re-routes into the same aisles", "more blocks",
             "failed yields", "deadlock spreads"),
            ("C", "S"),
            ("robots", "floor_grid", "expert:ROUTING") + _sub("SUB-COLLISION", "SUB-ROUTE"),
            "percolation: past a density, local blocks join into one jam"),
    DKEvent(3, "backpressure_cascade", "Backpressure cascade",
            ("a stage stops", "its input piles up", "the stage upstream cannot hand over",
             "it stops too", "back to the dock, which refuses arrivals"),
            ("I", "S"),
            ("arrivals", "zone:INTAKE", "zone:SORTING", "zone:DISPATCH")
            + _exp("INTAKE", "SORTING", "DISPATCH"),
            "one stoppage becomes every stage's stoppage"),
    DKEvent(4, "storage_lock", "Storage lock",
            ("shelves full", "robots cannot drop", "robots held",
             "nothing moves out to dispatch", "shelves stay full"),
            ("C", "I", "S"),
            ("zone:TEMPORARY_STORAGE", "robots", "expert:RESOURCE") + _sub("SUB-STORAGE"),
            "a circular wait the facility cannot leave without help from outside the loop"),
    DKEvent(5, "coordination_collapse", "Coordination collapse",
            ("messages late or dropped", "retries and re-asks", "more traffic",
             "more delays and holds"),
            ("I", "C", "S"),
            ("bus", "directory"),
            "congestion collapse: load rises as throughput falls"),
    DKEvent(6, "misinformation_cascade", "Misinformation cascade",
            ("a sub-agent states a false fact (battery, free point, ready task)",
             "its parent acts on it", "unsafe assignments", "strandings",
             "more queries to the same false source"),
            ("C", "I", "S"),
            _sub("SUB-BATTERY", "SUB-CHARGING", "SUB-STORAGE", "SUB-QUEUE",
                 "SUB-ASSIGNMENT", "SUB-COLLISION"),
            "one wrong answer is multiplied by every decision built on it"),
    DKEvent(7, "synchronised_exhaustion", "Synchronised exhaustion",
            ("robots drain in step", "all seek charge together",
             "capacity falls to zero at once", "the backlog surges",
             "all drain in step again"),
            ("C", "S"),
            ("robots", "batteries", "charge_points"),
            "the fleet's timing locks together, so losses add instead of averaging out"),
    DKEvent(8, "governance_lockout", "Governance lockout",
            ("rejections rise", "the supervisor tightens policy", "more decisions refused",
             "work held back", "more pressure"),
            ("S", "C"),
            ("supervisor", "policy_gate", "expert:PLANNER"),
            "a control loop that amplifies instead of damping"),
    DKEvent(9, "hollow_activity_collapse", "Hollow-activity collapse",
            ("agents keep deciding and reporting", "nothing moves",
             "the facility reads as busy", "nothing intervenes"),
            ("I", "C", "S"),
            _exp("PLANNER", "SCHEDULING") + _sub("SUB-DEADLINE") + ("tasks",),
            "a total work stoppage hidden behind normal activity"),
    DKEvent(10, "timetable_cliff", "Timetable cliff",
            ("a delay pushes parcels past a van's departure",
             "they wait a whole van interval", "more parcels miss the next van"),
            ("S",),
            ("vans_and_routes", "parcels", "expert:DISPATCH"),
            "a threshold: a small delay becomes a full-interval loss per route"),
    DKEvent(11, "silent_subagent_cascade", "Silent sub-agent cascade",
            ("a sub-agent stops answering", "its parent times out, retries or waits",
             "the parent's own outputs stop",
             "the agents and robots depending on it starve"),
            ("C", "S", "I"),
            _ALL_SUBAGENTS,
            "one silent member stops a whole branch"),
    DKEvent(12, "refusal_cascade", "Refusal cascade",
            ("a sub-agent refuses wrongly", "the parent asks again", "refused again",
             "the resource is never granted", "robots run flat or stay loaded"),
            ("C", "I", "S"),
            _sub("SUB-CHARGING", "SUB-STORAGE", "SUB-ASSIGNMENT")
            + ("charge_points", "zone:TEMPORARY_STORAGE"),
            "an agent switches on a physical loop (1 or 4)"),
    DKEvent(13, "hierarchy_decapitation", "Hierarchy decapitation",
            ("an expert fails", "every sub-agent under it goes idle",
             "its function stops for the whole facility"),
            ("C", "I", "S"),
            _ALL_EXPERTS + _ALL_SUBAGENTS,
            "one node takes its subtree and everything downstream of it out"),
    DKEvent(14, "model_fallback_storm", "Model-layer fallback storm",
            ("the model layer slows or fails",
             "consultations close without a decision",
             "every expert falls back to rules at once", "decisions degrade together"),
            ("S", "C"),
            ("model_layer",) + _ALL_EXPERTS,
            "one shared dependency makes all experts fail together"),
    DKEvent(15, "decision_herding", "Decision herding",
            ("experts react to the same signal the same way", "contention",
             "each corrects", "all over-correct together"),
            ("C", "S"),
            _exp("PLANNER", "SCHEDULING", "ROUTING", "RESOURCE") + ("robots",),
            "synchronised decisions add instead of averaging out"),
    DKEvent(16, "delegation_churn", "Delegation churn",
            ("tasks released, handed over and reassigned", "each hand-over resets progress",
             "more tasks wait", "more reassignment"),
            ("C", "S"),
            ("expert:SCHEDULING", "robot_agents", "tasks") + _sub("SUB-QUEUE"),
            "work circulates without being done; effort grows as output falls"),
    DKEvent(17, "agent_conflict_loop", "Agent conflict loop",
            ("two agents act on contradicting beliefs", "each undoes the other",
             "neither settles"),
            ("C", "S"),
            _exp("ROUTING", "SCHEDULING", "RESOURCE") + _sub("SUB-COLLISION"),
            "neither can win, so the loop never settles on its own"),
    DKEvent(18, "misclassification_cascade", "Misclassification cascade",
            ("a gate or sorting sub-agent misjudges a barcode, destination or priority",
             "parcels go to the wrong bag or van, or come back from sorting",
             "rework loads the same sub-agents", "more errors under load"),
            ("S", "C"),
            _sub("SUB-VALIDATION", "SUB-REGISTRATION", "SUB-BARCODE", "SUB-DESTINATION",
                 "SUB-PRIORITY") + ("expert:SORTING", "bag_room", "vans_and_routes"),
            "errors create the load that creates more errors; nothing checks these judgements"),
    DKEvent(19, "bag_room_lock", "Bag-room lock",
            ("bags not sealed or handed over", "open bags fill", "dispatch cannot pack",
             "parcels pile up at the back door", "upstream stops"),
            ("I", "S"),
            ("bag_room", "zone:DISPATCH", "expert:DISPATCH") + _sub("SUB-MANIFEST", "SUB-PACKING"),
            "a dispatch-side start of the backpressure cascade, with a circular wait"),
    DKEvent(20, "rescue_starvation", "Rescue starvation",
            ("flat robots need rescue", "a rescue needs a free charge point",
             "the points are held by robots that are low too", "no rescue",
             "more robots strand in the aisles"),
            ("C", "I", "S"),
            ("recovery_crew", "charge_points", "robots", "batteries", "floor_grid"),
            "the facility's own repair competes for the resource whose lack it repairs",
            verified="stated in simulation/recovery.py"),
    DKEvent(21, "peer_consultation_coupling", "Peer-consultation coupling",
            ("an expert waits on a peer's view", "the peer is waiting or slow",
             "decisions stall along the chain", "work waits on several stages at once"),
            ("C", "S"),
            ("peer_discussion",) + _ALL_EXPERTS,
            "one slow expert stalls every expert that consults it"),
    DKEvent(22, "dependency_cascade", "Dependency cascade",
            ("a task fails or stalls", "every task depending on it stays not ready",
             "robots idle while queues grow", "fallbacks and re-releases add churn"),
            ("C", "S"),
            ("tasks", "expert:SCHEDULING"),
            "one stuck task blocks a whole chain of tasks"),
)

BY_KEY: Dict[str, DKEvent] = {e.key: e for e in DK_EVENTS}


def event(key: str) -> DKEvent:
    """The catalogue entry by key, e.g. `event("energy_cascade")`."""
    return BY_KEY[key]


def events_for(element: str) -> Tuple[DKEvent, ...]:
    """The DK events whose loop runs through `element` (a key of ELEMENTS)."""
    return tuple(e for e in DK_EVENTS if element in e.elements)


def uncovered() -> Tuple[str, ...]:
    """Elements in scope that no DK event runs through; empty by design."""
    used = {el for e in DK_EVENTS for el in e.elements}
    return tuple(el for el in ELEMENTS if el not in used)
