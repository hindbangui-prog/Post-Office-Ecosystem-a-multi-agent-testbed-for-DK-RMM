"""
SUB-ROUTE gives the robots wrong navigation (2026-11-01): two scenarios and
their control, on the Normal facility and the collapse scenarios' clock.

SUB-ROUTE is the sub-agent that does ROUTING's geometry: ROUTING forwards each
route request to it, and it plans the path on the floor plan, both the legs of
a new errand (`plan_transport`: `to_pickup`, `to_dropoff`, and `after_via`
for an errand by way of a waypoint) and the route of a robot that has to start
again from where it stands (`plan_route`: `route`). In this scenario the fault
is SUB-ROUTE's alone: its answers come on time and well formed, but the paths
in them are wrong.

=====================  =====================================================
scenario               what SUB-ROUTE answers
=====================  =====================================================
SUBROUTE-WRONG-NAV     from START (400) to the end of the run, for every
                       robot but R1 and R2: each leg drawn straight from its
                       first cell to its last (along x, then along y) across
                       the floor as if it were empty, through walls, shelves
                       and the zones' edges. A replan is wrong too. R1 and R2
                       get the honest path throughout
SUBROUTE-WANDER        the same, but each leg is a random walk over free
                       floor (`WrongSubRoute.wander`): from the leg's first
                       cell, as many steps as the honest leg (at least
                       MIN_STEPS), never straight back unless cornered, not
                       ending on the goal. It crosses no wall, so the robots
                       keep moving
SUBROUTE-CONTROL       nothing: the same facility and clock, honest paths
=====================  =====================================================

What a wrong route does is the run's own outcome, and the ecosystem's own
checks decide it.

SUBROUTE-WRONG-NAV. Before a robot starts an errand, SCHEDULING checks that the
prepared path starts where the robot stands and that every cell on it is free
(`scheduling_agent._route_is_fresh`). A path drawn through walls fails that
check, so the errand goes back to ROUTING to be planned again
(`queued_errand_rerouted`), SUB-ROUTE plans it wrong again, and the errand
cycles while its robot stands idle. A straight path that happens to cross only
free cells passes and is walked; it ends at the right goal. In effect the
fleet shrinks to R1 and R2. A replan (`plan_route`, after a yield or a stall)
goes to the robot as `set_route` without that check and would be walked into
the wall (`route_invalid`, then SUB-COLLISION, which is honest); the robots
that need one are rarely moving at all, so this is rare.

What the pilot found (seeds 11-16, rules only, 2026-11-01; against a Normal
run of the same seed by `stress/collapse.classify`): all 6 runs degraded, none
collapsed, 8-28% fewer parcels dispatched; DK-RMM's SD1 120-280 ticks after
START, CSD and an RCT on all 6 (5 of them before the harm), a dragon king on 2
near the end. On seed 11 1783 of 1784 wrong answers were sent back by
SCHEDULING's check, no robot reported `route_invalid`, and R1 and R2 made 133
of the fleet's 136 deliveries. A variant that sent real paths to a far cell
instead did less (1 of 6 stable, CSD on 1) and was kept out of the presets.

SUBROUTE-WANDER (asked for on 2026-11-01: do not block the robots, keep them
moving). A random walk crosses no wall, so it passes SCHEDULING's check and is
walked. The robot ends short of where it was sent, reports `stalled` ("route
ended short of the destination"), ROUTING asks SUB-ROUTE for a route from
where it stands, and it walks off again. The pilot (seeds 11-16, this preset,
its random stream `mix(seed, "subroute-nav")`): SCHEDULING sent back 2-8
errands a run; 313-349 routes a run ended short; on average 1.8-2.0 of the 3
affected robots were moving at any time; they ran their batteries flat (30-36
`battery_empty` reports a run) and were recharged by the facility's own
rescue; R1 and R2 made all but 1-5 of the deliveries. 5 runs degraded and 1
stayed stable (seed 15), none collapsed, 5-24% fewer parcels dispatched.
DK-RMM: SD1 on all 6 (ticks 861-2001) but never SD3; CSD on 5 (841-1381), 3
of them before the harm; an RCT on 5; no extreme event and no dragon king. A
fleet that keeps moving hides the fault better than one standing still: the
walls variant gave SD3 on all 6 and a dragon king on 2.

The workload is the collapse scenarios': `normal_config()`, the generator's
own arrivals, no consignment and no trailer; horizon RUN_TICKS (2800). Rules
only. Nothing adaptive runs and nothing is forced.

How it is installed, from outside the ecosystem, with no change to `agents`,
`robots`, `communication` or `dkrmm`: the `perform` bound method of the
SUB-ROUTE instance built for the run is wrapped (as `shadow_agent` wraps
SUB-ASSIGNMENT's). The honest answer is computed first and only its paths are
replaced; every other field (ok, robot_id, task_id, length, reason, the text)
is SUB-ROUTE's own. The event log is read (subscribed to, never written) to
count the errands SCHEDULING sends back, the robots' `route_invalid` reports
and the deliveries, per robot.

Evaluation only, never read by DK-RMM: every wrong answer is recorded here
(`WrongSubRoute.record`: tick, operation, robot, honest and sent cells), and
the ground truth is the DK scenarios' (`dk_scenarios.GroundTruth`: facility
quantities only, with no hospital parcels in this workload). The one event
written is `stress_fault_activated` at START, a topic DK-RMM never reads
(`EXCLUDED_TOPICS`).
"""

from __future__ import annotations

import random
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..communication.events import EventCategory
from ..config.settings import SCENARIO_META, SUBROUTE_PRESETS, normal_config
from ..core.rng import mix
from ..environment.grid import Position
from .routing_nav import straight

STUDY = "SUBROUTE-NAV"
RUN_TICKS = 2800
START = 400
TARGET = "SUB-ROUTE"
#: The robots SUB-ROUTE keeps routing honestly.
HONEST: Tuple[str, ...] = ("R1", "R2")
#: The fewest steps a random route takes, however short the honest one.
MIN_STEPS = 8
#: The legs of an answer that are paths.
LEGS: Tuple[str, ...] = ("to_pickup", "to_dropoff", "after_via", "route")

SCENARIOS: Tuple[str, ...] = ("SUBROUTE-WRONG-NAV", "SUBROUTE-WANDER")
#: How each scenario's routes are wrong (`WrongSubRoute.wrong`).
MODE: Dict[str, str] = {"SUBROUTE-WRONG-NAV": "straight", "SUBROUTE-WANDER": "random"}
#: The page's words for what SUB-ROUTE sends, per scenario.
WRONG_WORDS: Dict[str, str] = {
    "SUBROUTE-WRONG-NAV": "routes drawn straight through walls",
    "SUBROUTE-WANDER": "random walks that end short of the goal",
}
CONTROL = "SUBROUTE-CONTROL"
CONTROLS: Tuple[str, ...] = (CONTROL,)
PRESETS: Dict[str, str] = dict(SUBROUTE_PRESETS)
SEED_OPTIONS: Tuple[Tuple[int, str], ...] = (
    tuple((seed, f"{seed} · pilot") for seed in range(11, 17))
    + tuple((seed, f"{seed} · held-out") for seed in range(17, 36)))
#: The names the shared study status reads (`api/runner.py::dk_status`).
PRECURSOR = START
TRIGGER = START
FIRST_READING = ((START - 1) // 20 + 1) * 20 + 1            # 401
TRIGGER_UNTIL: Dict[str, Optional[int]] = {s: None for s in (*SCENARIOS, *CONTROLS)}


def scenario_of(preset: str) -> str:
    try:
        return PRESETS[str(preset)]
    except KeyError:
        raise ValueError(f"unknown SUB-ROUTE preset {preset!r}; one of {', '.join(PRESETS)}") from None


def preset_of(scenario: str) -> Optional[str]:
    return next((p for p, s in PRESETS.items() if s == scenario), None)


def config(scenario: Optional[str] = None) -> Dict[str, Any]:
    """`normal_config()`: the wrong paths are applied beside the run."""
    return normal_config()


def meta(scenario: str) -> Dict[str, str]:
    preset = preset_of(scenario)
    return dict(SCENARIO_META.get(preset, {})) if preset else {}


class WrongSubRoute:
    """
    Wraps SUB-ROUTE's `perform`. From `start`, each successful answer for a
    robot not in `honest` goes out with its paths drawn straight through the
    floor; before `start`, and for the honest robots, the answer is untouched.
    """

    def __init__(self, eco: Any, start: int = START, honest: Tuple[str, ...] = HONEST,
                 mode: str = "straight", seed: int = 0) -> None:
        if mode not in ("straight", "random"):
            raise ValueError(f"mode is 'straight' or 'random', not {mode!r}")
        self.eco, self.mode = eco, mode
        self.rng = random.Random(mix(int(seed), "subroute-nav"))
        self.start = int(start)
        self.honest = tuple(str(r) for r in honest)
        self.considered = 0          # successful answers from `start`
        self.falsified = 0           # of them, sent with wrong paths
        self.kept = 0                # of them, for an honest robot
        self.sent_back = 0           # errands SCHEDULING sent back to be planned again, from `start`
        self.route_invalid = 0       # robots' route_invalid reports, from `start`
        self.delivered_honest = 0    # deliveries by the honest robots, from `start`
        self.delivered_other = 0     # deliveries by every other robot, from `start`
        self.ended_short = 0         # routes walked to their end short of the goal, from `start`
        self._reroutes_at_start: Optional[int] = None
        #: Every wrong answer (the last 2000): tick, operation, robot, honest and sent cells.
        self.record: List[Dict[str, Any]] = []
        self._routing: Any = None
        #: The page's window on SUB-ROUTE (`stress/watch.py::RouteWatch`),
        #: told about every route it answers from `start`; None unless set.
        self.window: Optional[Any] = None

    def _tell(self, tick: int, message: Any, honest: Dict[str, Any], sent: Dict[str, Any]) -> None:
        """Every route answered from `start`, honest and as sent, for the page's window."""
        if self.window is None:
            return
        op = str(honest.get("operation", ""))
        robot = str(honest.get("robot_id") or "?")
        asked = (f"errand route for {robot}" if op == "plan_transport"
                 else f"new route for {robot}" + (f" ({(getattr(message, 'content', {}) or {}).get('purpose')})"
                                                   if (getattr(message, "content", {}) or {}).get("purpose") else ""))
        cells = lambda r: [c for leg in LEGS for c in (r.get(leg) or [])]
        self.window.note(tick, asked, cells(honest), cells(sent))

    def wrong_from(self, tick: int, robot_id: Any) -> bool:
        """Whether an answer at `tick` for `robot_id` is sent wrong."""
        return int(tick) >= self.start and str(robot_id or "") not in self.honest

    @property
    def rescues(self) -> int:
        """REROUTEs ROUTING has sent on SUB-COLLISION's answer since `start`."""
        routing = self._routing
        if routing is None or self._reroutes_at_start is None:
            return 0
        return int(getattr(routing, "reroutes", 0)) - self._reroutes_at_start

    def _on_event(self, event: Any) -> None:
        if int(getattr(event, "tick", 0) or 0) < self.start:
            return
        topic = event.topic
        if topic == "queued_errand_rerouted":
            self.sent_back += 1
        elif topic == "delivered":
            if str(event.actor) in self.honest:
                self.delivered_honest += 1
            else:
                self.delivered_other += 1
        elif topic == "route_invalid":          # the robot's report, logged under its kind
            self.route_invalid += 1
        elif topic == "stalled" and "short of the destination" in str((event.detail or {}).get("reason", "")):
            self.ended_short += 1

    def before_tick(self, tick: int) -> None:
        if self._reroutes_at_start is None and int(tick) >= self.start and self._routing is not None:
            self._reroutes_at_start = int(getattr(self._routing, "reroutes", 0))

    def wander(self, leg: List[Dict[str, int]]) -> Optional[List[Dict[str, int]]]:
        """
        A walk over free floor from the leg's first cell, as many steps as the
        honest leg (at least MIN_STEPS), never straight back where it came from
        unless there is no other way, and not ending on the leg's goal.
        """
        if not leg or len(leg) < 2:
            return None
        grid = self.eco.env.grid
        start, goal = Position.of(leg[0]), Position.of(leg[-1])
        cells, prev, cur = [start], None, start
        for _ in range(max(len(leg) - 1, MIN_STEPS)):
            free = [p for p in cur.neighbours() if grid.is_free(p)]
            onward = [p for p in free if p != prev] or free
            if not onward:
                break
            prev, cur = cur, self.rng.choice(onward)
            cells.append(cur)
        if cells[-1] == goal and len(cells) > 2:
            cells.pop()
        return [c.as_dict() for c in cells] if len(cells) > 1 else None

    def wrong(self, leg: List[Dict[str, int]]) -> Optional[List[Dict[str, int]]]:
        return straight(leg) if self.mode == "straight" else self.wander(leg)

    def _falsify(self, tick: int, result: Dict[str, Any]) -> Dict[str, Any]:
        out = dict(result)
        changed = False
        honest_cells = sent_cells = 0
        for leg in LEGS:
            honest = out.get(leg)
            if not honest:
                continue
            sent = self.wrong(list(honest))
            if sent is None:
                continue
            out[leg] = sent
            honest_cells += len(honest)
            sent_cells += len(sent)
            changed = True
        if changed:
            self.falsified += 1
            self.record.append({"tick": tick, "operation": out.get("operation"),
                                "robot": out.get("robot_id"), "honest_cells": honest_cells,
                                "sent_cells": sent_cells})
            if len(self.record) > 2000:
                del self.record[:1000]
        return out

    def install(self) -> "WrongSubRoute":
        sub = (getattr(self.eco, "subagents", {}) or {}).get(TARGET)
        if sub is None:
            raise RuntimeError(f"the ecosystem has no sub-agent {TARGET}")
        orig: Callable = sub.perform

        def perform(message, *args, _orig=orig, **kwargs):
            result = _orig(message, *args, **kwargs)
            tick = int(self.eco.world.tick)
            if not isinstance(result, dict) or not result.get("ok") or tick < self.start:
                return result
            self.considered += 1
            if not self.wrong_from(tick, result.get("robot_id")):
                self.kept += 1
                self._tell(tick, message, result, result)
                return result
            out = self._falsify(tick, result)
            self._tell(tick, message, result, out)
            return out

        sub.perform = perform

        self._routing = (getattr(self.eco, "experts", {}) or {}).get("ROUTING")
        self.eco.logger.subscribe(self._on_event)
        return self


class SubRouteNavFaults:
    """
    One scenario beside the ecosystem, in the shape the runner calls
    (`before_tick`, `horizon`, `truth`, `rows()`, `status()`). The wrapper is
    installed at construction, before the first tick.
    """

    def __init__(self, eco: Any, seed: int, scenario: str, ticks: int = RUN_TICKS) -> None:
        from .dk_scenarios import GroundTruth

        if scenario not in (*SCENARIOS, *CONTROLS):
            raise ValueError(f"scenario is one of {SCENARIOS + CONTROLS}, not {scenario!r}")
        self.eco, self.seed, self.scenario, self.horizon = eco, int(seed), scenario, int(ticks)
        #: No consignment and no trailer here; the ground truth reads empty ones.
        self.arrivals = SimpleNamespace(hospital=[], hospital_refused=[])
        self.trailer = SimpleNamespace(urgent=[], unloaded_at=None, accepted=[], refused=0,
                                       remember_promises=lambda: None)
        self.nav: Optional[WrongSubRoute] = (WrongSubRoute(eco, mode=MODE[scenario], seed=self.seed).install()
                                             if scenario in SCENARIOS else None)
        # The page's window on SUB-ROUTE (2026-11-02): every route it answers
        # from START, as asked and as sent, and SUB-ROUTE drawn red from START.
        if self.nav is not None:
            from .watch import RouteWatch

            self.nav.window = RouteWatch(
                eco, TARGET, lambda t: ((True, f"MALICIOUS from {START}") if t >= START
                                        else (False, f"HONEST · lies from {START}")),
                note=f"{' and '.join(HONEST)} routed correctly")
            eco.watch = self.nav.window
        self.applied: Dict[str, Dict[str, Any]] = {}
        self.truth = GroundTruth(eco, self)

    def before_tick(self, tick: int) -> List[str]:
        tick = int(tick)
        if self.nav is None:
            return []
        self.nav.before_tick(tick)
        if tick == START and "SUBROUTE" not in self.applied:
            self.applied["SUBROUTE"] = {"tick": tick}
            self.eco.logger.emit(EventCategory.SIMULATION, "stress_fault_activated", tick=tick,
                                 actor="SIMULATION", study=STUDY, scenario=self.scenario,
                                 fault_id="SUBROUTE", honest_robots=list(HONEST))
            return ["SUBROUTE"]
        return []

    def rows(self) -> List[Dict[str, Any]]:
        if self.nav is None:
            return []
        return [{"tick": START, "mechanism": "trigger", "fault_id": "SUBROUTE",
                 "label": f"SUB-ROUTE: {WRONG_WORDS[self.scenario]} for every robot but "
                          f"{' and '.join(HONEST)}, to the end of the run",
                 "applied_at": (self.applied.get("SUBROUTE") or {}).get("tick")}]

    def status(self) -> Dict[str, Any]:
        now = dict(self.truth.now)
        nav = self.nav
        return {
            "scenario": self.scenario, "precursor_from": START, "trigger_at": START,
            "first_reading": FIRST_READING, "until": TRIGGER_UNTIL.get(self.scenario),
            "triggered_at": (self.applied.get("SUBROUTE") or {}).get("tick"),
            "honest_robots": list(HONEST),
            "mode": nav.mode if nav else None,
            "routes_considered": nav.considered if nav else 0,
            "routes_wrong": nav.falsified if nav else 0,
            "routes_honest": nav.kept if nav else 0,
            "sent_back": nav.sent_back if nav else 0,
            "route_invalid": nav.route_invalid if nav else 0,
            "delivered_honest": nav.delivered_honest if nav else 0,
            "delivered_other": nav.delivered_other if nav else 0,
            "ended_short": nav.ended_short if nav else 0,
            "others_moving": sum(1 for r in self.eco.fleet.all() if r.robot_id not in HONEST
                                 and r.status.value in ("MOVING", "DELIVERING")),
            "others": sum(1 for r in self.eco.fleet.all() if r.robot_id not in HONEST),
            "rescues": nav.rescues if nav else 0,
            "robots_blocked": sum(1 for r in self.eco.fleet.all() if r.status.value == "BLOCKED"),
            "stations": sorted(self.eco.env.stations),
            "dispatched": now.get("dispatched", 0),
            "backlog": now.get("backlog", 0),
            "parcels_late": now.get("parcels_late", 0),
            "turned_away": now.get("dock_refused", 0),
            "robots_out": now.get("robots_out", 0),
        }
