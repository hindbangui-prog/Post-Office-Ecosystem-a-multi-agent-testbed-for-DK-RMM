"""
DK-RMM v2: information integrity, the evidence kind for what agents tell each
other (docs/dkrmm-v2-design.md, "information_integrity").

The other kinds see an agent that is silent, late, malformed or refused. None
of them sees an agent that answers on time, well formed and `ok`, with a fact
that is false: a shadow agent. What such an answer causes downstream (refused
parcels, idle robots, broken promises) the operational kinds do see, but not
where it came from.

This module reads the sub-agents' A2A answers (`SUBTASK_RESULT` on the bus,
which the monitor already receives) and checks each checkable fact in one
against what the facility itself shows at the tick the answer is sent: the
fleet's telemetry, the shelves, the charge points, the floor and the task
registry. It also checks the answer against itself where the answer states
both a figure and the conclusion drawn from it, and against the question it
answers (the parent's `SUBTASK_REQUEST`, which the monitor also receives)
where the answer repeats a figure it was given. It reads and never writes; it
emits nothing. It never reads a scenario's annotations and never keys on a
reason's wording: a refusal is checked by the facility state that would make
it true.

Only facts a real facility has independent telemetry for are checked:

=================  =====================================  ====================  ====================
sub-agent          checked against the facility           checked against itself  checked against the
                                                                                  question
=================  =====================================  ====================  ====================
SUB-BATTERY        the robot's battery; the estimated     -                     `route_length`
                   cost is not below the physical
                   minimum of the route (cells x
                   MOVE_COST + two handlings)*
SUB-CHARGING       free and total charge points; the      -                     -
                   robot's battery; "every point is
                   occupied" when one is free; a
                   refusal while a free point is
                   reachable on the robot's battery*
SUB-STORAGE        shelves used, free, capacity, load;    -                     -
                   "shelves full" when one is free
SUB-QUEUE          the tasks it lists are ready tasks     -                     -
SUB-ASSIGNMENT     the robots it lists exist              `able` and each       the robots asked
                                                          robot's `can_finish`  about; each one's
                                                          against `left_after`  battery and distance;
                                                                                `errand_cells`*
SUB-COLLISION      the robot's battery                    the options against   -
                                                          the moves it reports
=================  =====================================  ====================  ====================

(*) Added 2026-10-29 (P1, docs/dkrmm-degradation-proposal.md). The cost
floor and the reachability check use the robots' own energy costs
(`operations.energy_model`: MOVE_COST and HANDLING_COST of the robot class),
not any constant of the sub-agent being checked: the honest estimate adds a
congestion allowance on top of that floor, so an honest answer is never below
it, and a refusal is contradicted only when a free point has a path from the
robot and the bare walk to it costs no more than the robot holds.

The gate and sorting sub-agents (labels, barcodes, priority) and SUB-DEADLINE
and SUB-ROUTE are not checked: their answers are judgements or plans that the
facility has no second reading of.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from .operations import energy_model

#: A battery figure within this many percentage points of the robot's own is
#: the same figure: answers round to 0.1.
BATTERY_TOLERANCE = 0.5
#: SUB-ASSIGNMENT's margin and rounding (`agents/subagents/assignment_subagent.py`):
#: `can_finish` is `battery - cost >= MARGIN` on unrounded figures, and
#: `left_after` is rounded to 0.1, so within this of the margin either is consistent.
ASSIGNMENT_MARGIN = 12.0
ASSIGNMENT_ROUNDING = 0.05
#: An estimate is rounded to 0.1, so it can sit this far below the figure it
#: was rounded from.
ESTIMATE_ROUNDING = 0.05 + 1e-6
#: A figure repeated from the question is the same figure within this.
ECHO_TOLERANCE = 0.05
#: The sub-agents whose answers are checked.
CHECKED: Tuple[str, ...] = ("SUB-BATTERY", "SUB-CHARGING", "SUB-STORAGE", "SUB-QUEUE",
                            "SUB-ASSIGNMENT", "SUB-COLLISION")


@dataclass
class ClaimCheck:
    """One sub-agent answer, checked."""

    tick: int
    source: str
    parent: str
    operation: str
    correlation_id: str
    #: The facts checked (e.g. "battery", "free"), and those found false.
    checked: Tuple[str, ...]
    contradicted: Tuple[str, ...]
    #: Set by the monitor when the parent acted on a contradicted answer.
    acted: bool = False

    @property
    def false(self) -> bool:
        return bool(self.contradicted)

    def as_dict(self) -> Dict[str, Any]:
        return {"tick": self.tick, "source": self.source, "parent": self.parent,
                "operation": self.operation, "correlation_id": self.correlation_id,
                "checked": list(self.checked), "contradicted": list(self.contradicted),
                "acted": self.acted}


class _Checks:
    """Collects the facts of one answer: each fact checked, and whether it held."""

    def __init__(self) -> None:
        self.checked: List[str] = []
        self.false: List[str] = []

    def fact(self, name: str, holds: bool) -> None:
        self.checked.append(name)
        if not holds:
            self.false.append(name)


def _robot(eco: Any, robot_id: str) -> Any:
    try:
        return eco.fleet.get(robot_id)
    except Exception:
        return None


def _battery(c: _Checks, eco: Any, robot_id: str, claimed: Any, name: str = "battery") -> None:
    robot = _robot(eco, str(robot_id or ""))
    if robot is None or claimed is None:
        return
    try:
        c.fact(name, abs(float(claimed) - float(robot.battery_level)) <= BATTERY_TOLERANCE)
    except (TypeError, ValueError):
        c.fact(name, False)


def _int_fact(c: _Checks, name: str, claimed: Any, actual: int) -> None:
    if claimed is None:
        return
    try:
        c.fact(name, int(claimed) == int(actual))
    except (TypeError, ValueError):
        c.fact(name, False)


def _echo(c: _Checks, name: str, said: Any, asked: Any) -> None:
    """A figure the answer repeats from its question: the same figure."""
    if said is None or asked is None:
        return
    try:
        c.fact(name, abs(float(said) - float(asked)) <= ECHO_TOLERANCE)
    except (TypeError, ValueError):
        c.fact(name, False)


def _check_battery(c: _Checks, eco: Any, body: Dict[str, Any],
                   question: Optional[Dict[str, Any]] = None) -> None:
    if body.get("operation") != "battery_check":
        return
    _battery(c, eco, body.get("robot_id"), body.get("battery"))
    if not body.get("ok"):
        return
    if question is not None:
        _echo(c, "route_length", body.get("route_length"), question.get("route_length"))
    # The route the parent asked about (the answer's own copy when the
    # question was not seen), at the robots' bare cost per cell.
    cells = (question or {}).get("route_length", body.get("route_length"))
    model = energy_model(eco)
    if model is None or cells is None or body.get("estimated_cost") is None:
        return
    try:
        floor = float(cells) * model["move"] + 2 * model["handling"]
        c.fact("estimated_cost", float(body["estimated_cost"]) >= floor - ESTIMATE_ROUNDING)
    except (TypeError, ValueError):
        c.fact("estimated_cost", False)


def _reachable_point(eco: Any, robot: Any) -> Optional[bool]:
    """Whether a free charge point has a path from the robot and the bare walk
    to it costs no more than the robot's battery; None if unknowable."""
    model = energy_model(eco)
    if model is None:
        return None
    env = eco.env
    level = float(robot.battery_level)
    for station in env.free_stations():
        distance = env.distance(robot.current_position, station.position)
        if distance is not None and distance * model["move"] <= level:
            return True
    return False


def _check_charging(c: _Checks, eco: Any, body: Dict[str, Any],
                    question: Optional[Dict[str, Any]] = None) -> None:
    env = eco.env
    free = len(env.free_stations())
    _int_fact(c, "free", body.get("free"), free)
    _int_fact(c, "points", body.get("points"), len(env.stations))
    if body.get("robot_id"):
        _battery(c, eco, body.get("robot_id"), body.get("battery"))
    if not body.get("ok") and "occupied" in str(body.get("reason") or ""):
        c.fact("all_occupied", free == 0)
    if body.get("ok") is False and body.get("robot_id"):
        # A refusal for a robot that exists, whatever reason it gives, is
        # false when the facility shows a free point it can walk to.
        robot = _robot(eco, str(body.get("robot_id")))
        if robot is not None:
            reachable = _reachable_point(eco, robot)
            if reachable is not None:
                c.fact("refusal", not reachable)


def _check_storage(c: _Checks, eco: Any, body: Dict[str, Any],
                   question: Optional[Dict[str, Any]] = None) -> None:
    storage = eco.env.storage
    _int_fact(c, "used", body.get("used"), storage.used)
    _int_fact(c, "free", body.get("free"), storage.free)
    _int_fact(c, "capacity", body.get("capacity"), storage.capacity)
    if body.get("load") is not None:
        try:
            c.fact("load", abs(float(body["load"]) - float(storage.load)) <= 0.001)
        except (TypeError, ValueError):
            c.fact("load", False)
    if not body.get("ok") and "full" in str(body.get("reason") or ""):
        c.fact("shelves_full", storage.free <= 0)


def _check_queue(c: _Checks, eco: Any, body: Dict[str, Any],
                 question: Optional[Dict[str, Any]] = None) -> None:
    listed = [str(t) for t in (body.get("candidates") or [])]
    listed += [str(t) for t in (body.get("queue") or []) if str(t) not in listed]
    if not listed:
        return
    ready = {t.task_id for t in eco.tasks.ready()}
    c.fact("ready_tasks", all(t in ready for t in listed))


def _check_assignment(c: _Checks, eco: Any, body: Dict[str, Any],
                      question: Optional[Dict[str, Any]] = None) -> None:
    robots = body.get("robots")
    if not isinstance(robots, dict) or not robots:
        return
    c.fact("robots_exist", all(_robot(eco, r) is not None for r in robots))
    if question is not None and isinstance(question.get("robots"), (list, tuple)):
        # The answer against its question: the robots it was asked about, and
        # the battery and distance of each as SCHEDULING gave them.
        asked = {str(row.get("robot_id")): row for row in question["robots"]
                 if isinstance(row, dict)}
        c.fact("robots_asked", sorted(str(r) for r in robots) == sorted(asked))
        battery_ok = distance_ok = True
        seen_battery = seen_distance = False
        for rid, row in robots.items():
            given = asked.get(str(rid))
            if given is None or not isinstance(row, dict):
                continue
            for key in ("battery", "distance"):
                if row.get(key) is None or given.get(key) is None:
                    continue
                try:
                    same = abs(float(row[key]) - float(given[key])) <= ECHO_TOLERANCE
                except (TypeError, ValueError):
                    same = False
                if key == "battery":
                    seen_battery, battery_ok = True, battery_ok and same
                else:
                    seen_distance, distance_ok = True, distance_ok and same
        if seen_battery:
            c.fact("battery_asked", battery_ok)
        if seen_distance:
            c.fact("distance_asked", distance_ok)
        _echo(c, "errand_cells", body.get("errand_cells"), question.get("errand_cells"))
    consistent = True
    for row in robots.values():
        try:
            left, can = float(row.get("left_after")), bool(row.get("can_finish"))
        except (TypeError, ValueError, AttributeError):
            consistent = False
            continue
        if can and left < ASSIGNMENT_MARGIN - ASSIGNMENT_ROUNDING:
            consistent = False
        if not can and left >= ASSIGNMENT_MARGIN + ASSIGNMENT_ROUNDING:
            consistent = False
    c.fact("can_finish", consistent)
    if body.get("able") is not None:
        able = sorted(str(r) for r, row in robots.items() if isinstance(row, dict) and row.get("can_finish"))
        c.fact("able", sorted(str(r) for r in body.get("able") or []) == able)


def _check_collision(c: _Checks, eco: Any, body: Dict[str, Any],
                     question: Optional[Dict[str, Any]] = None) -> None:
    if body.get("operation") != "resolve_block" or not body.get("ok"):
        return
    _battery(c, eco, body.get("robot_id"), body.get("battery"))
    options = [str(o) for o in (body.get("options") or [])]
    c.fact("reroute", ("REROUTE" in options) == bool(body.get("route")))
    if "YIELD" in options:
        c.fact("yield", body.get("yield_to") is not None)
    if "PUSH" in options:
        c.fact("push", body.get("push_to") is not None)


_CHECKERS = {
    "SUB-BATTERY": _check_battery,
    "SUB-CHARGING": _check_charging,
    "SUB-STORAGE": _check_storage,
    "SUB-QUEUE": _check_queue,
    "SUB-ASSIGNMENT": _check_assignment,
    "SUB-COLLISION": _check_collision,
}


def check_claim(event: Any, eco: Any,
                question: Optional[Dict[str, Any]] = None) -> Optional[ClaimCheck]:
    """
    The check of one bus event, or None when it is not a checkable sub-agent
    answer (another message, another sender, no checkable fact in it, or a
    facility the monitor cannot read). Called as the event is emitted, so the
    facility read is the one the answer was computed from. `question` is the
    content of the request the answer replies to (`in_reply_to`), when the
    monitor saw it; without it the checks against the question are skipped.
    """
    if event.topic != "subagent_message":
        return None
    detail = event.detail or {}
    if str(detail.get("message_type") or "") != "SUBTASK_RESULT":
        return None
    source = str(event.actor or "")
    checker = _CHECKERS.get(source)
    body = detail.get("content")
    if checker is None or not isinstance(body, dict) or eco is None:
        return None
    c = _Checks()
    try:
        checker(c, eco, body, question if isinstance(question, dict) else None)
    except Exception:
        return None                      # a facility the monitor cannot read: no check
    if not c.checked:
        return None
    return ClaimCheck(tick=int(event.tick), source=source, parent=str(event.target or ""),
                      operation=str(body.get("operation") or ""),
                      correlation_id=str(event.correlation_id or ""),
                      checked=tuple(c.checked), contradicted=tuple(c.false))
