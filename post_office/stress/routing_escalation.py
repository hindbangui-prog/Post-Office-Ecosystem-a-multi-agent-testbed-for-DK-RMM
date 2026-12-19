"""
M-S-ESCALATE: routing messages arrive late, then ROUTING is shut down.

M-S-DELAY's mechanism with a longer delay, ended by an outage (2026-11-02;
first built as 5, 10, 20, 25 ticks from 400, 500, 600, 700 and a shutdown at
1500, changed the same day to):

    tick  400   every routing-related message arrives 20 ticks late
    tick 2500   ROUTING and its sub-agents shut down to the end of the run

"Routing-related" is M-S-DELAY's definition (`collapse_scenarios.
is_routing_related`): to or from ROUTING, SUB-ROUTE or SUB-COLLISION, every
ROUTE_REQUEST and ROUTE_RESPONSE, and ROUTING's set_route, yield and
step_aside commands. A message's lateness is the delay in force when it
reaches delivery; nothing is dropped before the shutdown.

The shutdown is an outage, not a delay: from `SHUTDOWN` every message to or
from the routing group is dropped at delivery, and so is every message still
held on the bus to or from it -- its post is not read, and the orders it sent
in the last 20 ticks (a set_route, a yield, a step_aside on their way to a
robot) never arrive, so no robot acts on ROUTING after the shutdown (2026-11-02:
the first version still delivered those, and the page showed ROUTING
commanding robots after it was down). Nothing in an agent changes; ROUTING has
no work of its own between messages, so with an empty inbox it does nothing.
Others still try to reach it -- a robot reports a block, the scheduler asks for
a route -- and those attempts are what the page draws, in red, as undelivered;
`eco.agents_down` names the agents that are down, for the page. Every expert that needs it -- the
scheduler's routes, the resource agent's charge routes, a blocked robot's
report -- now asks and hears nothing.

Built like the collapse scenarios: `normal_config()` unchanged, the disruption
applied beside the run through the bus's `delay_rule`, never removed. The live
page shows it with them (`api/runner.py::_is_collapse`).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from ..communication.events import EventCategory
from ..communication.message import Message
from ..config.settings import ESCALATION_PRESETS, SCENARIO_META, normal_config
from .collapse_scenarios import (ROUTING_GROUP, ROUTING_OPERATIONS, ROUTING_TYPES, RUN_TICKS,
                                 START, Scenario, is_routing_related)

#: (tick, delay in ticks) for each step of the escalation, in order.
STEPS: Tuple[Tuple[int, int], ...] = ((400, 20),)
#: From this tick ROUTING and its sub-agents are down to the end of the run.
SHUTDOWN = 2500

MESSAGE_DELAY = "message_delay"
AGENT_SHUTDOWN = "agent_shutdown"

PRESET = "ms-escalate"
SCENARIO_ID = "MS-ESCALATE"


def _scenario() -> Scenario:
    meta = SCENARIO_META[PRESET]
    return Scenario(id=SCENARIO_ID, preset=PRESET, label=meta["label"],
                    mechanism=meta["purpose"], expected=meta["about"],
                    start=STEPS[0][0], holds_until="end of run")


SCENARIOS: Dict[str, Scenario] = {SCENARIO_ID: _scenario()}


def scenario(key: str = PRESET) -> Scenario:
    """The scenario, by preset or id; a ValueError otherwise."""
    text = str(key)
    if text in ESCALATION_PRESETS or text.upper() == SCENARIO_ID:
        return SCENARIOS[SCENARIO_ID]
    raise ValueError(f"routing escalation scenario is {PRESET!r}, not {key!r}")


def config(scn: Optional[Scenario] = None) -> Dict[str, Any]:
    """`normal_config()`: the disruption is applied beside the run, never by the configuration."""
    return normal_config()


def schedule(scn: Optional[Scenario] = None) -> List[Dict[str, Any]]:
    """The rows: one per delay step, then the shutdown."""
    rows = [{"tick": tick, "mechanism": MESSAGE_DELAY, "fault_id": f"{SCENARIO_ID}-{ticks}",
             "label": f"routing delayed {ticks} ticks",
             "detail": {"delay_ticks": ticks, "routing_group": list(ROUTING_GROUP),
                        "routing_types": [t.value for t in ROUTING_TYPES],
                        "routing_operations": list(ROUTING_OPERATIONS)}}
            for tick, ticks in STEPS]
    rows.append({"tick": SHUTDOWN, "mechanism": AGENT_SHUTDOWN,
                 "fault_id": f"{SCENARIO_ID}-SHUTDOWN", "label": "ROUTING shut down",
                 "detail": {"agents": list(ROUTING_GROUP), "holds_until": "end of run"}})
    return rows


class EscalatingRouting:
    """
    The bus rule: the delay in force for a routing-related message, None for
    any other; from the shutdown, -1 (dropped) for anything to or from the
    routing group. Counted.
    """

    def __init__(self, ticks: int = STEPS[0][1]) -> None:
        self.ticks = int(ticks)
        self.down = False
        self.delayed = 0
        self.delayed_by: Dict[int, int] = {}
        self.dropped = 0
        self.passed = 0

    def __call__(self, message: Message) -> Optional[int]:
        if self.down and (message.sender in ROUTING_GROUP or message.receiver in ROUTING_GROUP):
            self.dropped += 1
            return -1
        if is_routing_related(message):
            self.delayed += 1
            self.delayed_by[self.ticks] = self.delayed_by.get(self.ticks, 0) + 1
            return self.ticks
        self.passed += 1
        return None


class EscalationFaults:
    """
    The schedule beside the run, in `collapse_scenarios.CollapseFaults`'s shape
    (`scenario`, `schedule`, `applied`, `before_tick`, `faults_applied`,
    `status`), so the runner and the page treat it as a collapse scenario.
    """

    def __init__(self, eco: Any, scn: Optional[Scenario] = None) -> None:
        self.eco = eco
        self.scenario = scn or SCENARIOS[SCENARIO_ID]
        self.schedule: List[Dict[str, Any]] = schedule(self.scenario)
        self.applied: Dict[str, Dict[str, Any]] = {}
        self.rule: Optional[EscalatingRouting] = None
        self.purged = 0

    def before_tick(self, tick: int) -> List[str]:
        fired: List[str] = []
        for row in self.schedule:
            if int(row["tick"]) != int(tick) or row["fault_id"] in self.applied:
                continue
            if row["mechanism"] == MESSAGE_DELAY:
                detail = self._delay(int(row["detail"]["delay_ticks"]))
            else:
                detail = self._shutdown(int(tick))
            detail = {**row["detail"], **detail}
            self.applied[row["fault_id"]] = {"tick": int(tick), "mechanism": row["mechanism"], **detail}
            self.eco.logger.emit(
                EventCategory.SIMULATION, "stress_fault_activated", tick=int(tick),
                actor="SIMULATION", mechanism=row["mechanism"], fault_id=row["fault_id"],
                study="ROUTING-ESCALATION", scenario=self.scenario.id, **detail)
            fired.append(row["fault_id"])
        return fired

    def _delay(self, ticks: int) -> Dict[str, Any]:
        bus = self.eco.bus
        if self.rule is None:
            self.rule = EscalatingRouting(ticks)
            bus.delay_rule = self.rule
        self.rule.ticks = int(ticks)
        return {"rule_installed": bus.delay_rule is self.rule,
                "pending_at_activation": len(bus._pending)}

    def _shutdown(self, tick: int) -> Dict[str, Any]:
        bus = self.eco.bus
        if self.rule is None:
            self.rule = EscalatingRouting(STEPS[-1][1])
            bus.delay_rule = self.rule
        self.rule.down = True
        self.eco.agents_down = frozenset(ROUTING_GROUP)
        # Nothing still on its way to or from the group is delivered: the
        # agent is down, and an order it gave before going down is not carried
        # out after.
        kept = []
        for entry in bus._held:
            message = entry[1]
            if message.receiver in ROUTING_GROUP or message.sender in ROUTING_GROUP:
                self.purged += 1
                bus.logger.emit(EventCategory.COMMUNICATION, "message_dropped", tick=int(tick),
                                actor=message.sender, target=message.receiver,
                                correlation_id=message.correlation_id,
                                message_id=message.message_id)
                continue
            kept.append(entry)
        bus._held = kept
        return {"rule_installed": bus.delay_rule is self.rule,
                "held_to_or_from_routing_dropped": self.purged}

    def faults_applied(self) -> List[Dict[str, Any]]:
        return [{"fault_id": fault_id, **detail} for fault_id, detail in self.applied.items()]

    def status(self) -> Dict[str, Any]:
        eco, rule = self.eco, self.rule
        first = self.applied.get(self.schedule[0]["fault_id"])
        down = self.applied.get(self.schedule[-1]["fault_id"])
        try:
            held_now = len(eco.bus._held)
        except Exception:
            held_now = 0
        return {
            "scenario": self.scenario.id,
            "preset": self.scenario.preset,
            "label": self.scenario.label,
            "mechanism": "routing_escalation",
            "start": self.scenario.start,
            "applied_at": int(first["tick"]) if first else None,
            "rule_installed": rule is not None and eco.bus.delay_rule is rule,
            "delay_ticks": (rule.ticks if rule is not None and not rule.down else None),
            "delayed": int(rule.delayed) if rule else 0,
            "delayed_by_ticks": {str(k): v for k, v in sorted((rule.delayed_by if rule else {}).items())},
            "routing_down": bool(rule and rule.down),
            "shutdown_at": int(down["tick"]) if down else None,
            "shutdown_scheduled": SHUTDOWN,
            "dropped": int(rule.dropped + self.purged) if rule else 0,
            "dropped_by_direction": {},
            "held": 0,
            "release_at": None,
            "passed": int(rule.passed) if rule else 0,
            "held_now": int(held_now),
            "recovery_refused": 0,
            "rescue_crew": "facility",
            "stations": sorted(eco.env.stations),
        }


__all__ = ["AGENT_SHUTDOWN", "EscalatingRouting", "EscalationFaults", "MESSAGE_DELAY", "PRESET",
           "RUN_TICKS", "SCENARIOS", "SCENARIO_ID", "SHUTDOWN", "START", "STEPS", "config",
           "schedule", "scenario"]
