"""
ROUTING gives the robots wrong navigation (2026-11-01): two scenarios and
their control, on the DK scenarios' workload and clock.

ROUTING is the expert that turns an errand into a route: it forwards the
request to SUB-ROUTE, which plans the path on the floor plan, and sends the
answer on (a ROUTE_RESPONSE to SCHEDULING, which hands it to the robot) or,
for a robot that has to start again from where it stands, sends the route to
the robot itself (a ROBOT_COMMAND `set_route`). In these scenarios ROUTING
passes on routes that are wrong, as an agent that has lost track of the floor
plan would, while answering on time and well formed:

==================  ========================================================
scenario            the route ROUTING sends
==================  ========================================================
ROUTING-WRONG-NAV   a straight line from start to goal (along x, then
                    along y) drawn across the floor as if it were empty:
                    through walls, shelves and the zones' edges. The robot
                    walks it until the next cell is not free, stops BLOCKED,
                    reports `route_invalid` and asks again; the new route
                    is wrong too while the fault holds
ROUTING-DETOUR      a real path, but by way of a far cell of the floor
                    (the farthest of a sample from start and goal): the
                    robot can walk it, cannot tell anything is wrong, and
                    spends the time and the battery
ROUTING-CONTROL     nothing: the same workload and trailer, honest routes
==================  ========================================================

When (fixed before any held-out run, from the probe on seeds 11-13,
2026-10-31):

1. **precursor**, from PRECURSOR (1400): ROUTING sends a wrong route with
   probability P_PRECURSOR (0.3), each one an independent draw from the
   run's own stream (`mix(seed, "routing-nav")`);
2. **trigger**, at TRIGGER (1802): the hospital's late trailer reaches the
   dock (F-S-SURGE's: 20 urgent parcels for Hradec first, then 20 ordinary;
   the DK scenarios' trigger), and from that tick to END (2300) every route
   ROUTING sends is wrong;
3. from END, ROUTING sends the honest route again.

The workload is the DK scenarios' (`dk_scenarios.DKArrivals`): the Normal
facility plus the hospital consignment of 20 urgent parcels arriving between
1400 and 3400; horizon 4400. Rules only. Nothing adaptive runs and nothing is
forced: what the robots, SCHEDULING and the floor do with the routes is the
run's own outcome.

How it is installed, from outside the ecosystem, with no change to `agents`,
`robots`, `communication` or `dkrmm`: the `send` bound method of the ROUTING
instance built for the run is wrapped. SUB-ROUTE still plans every route
honestly; the wrapper replaces the path in what ROUTING sends. Only the paths
change, never the message's other fields, its type, its recipient or its
timing.

Evaluation only, never read by DK-RMM: every wrong route is recorded here
(`WrongNavigation.record`: tick, kind, recipient, the honest and the sent
length), and the ground truth is the DK scenarios' (`dk_scenarios.GroundTruth`:
facility quantities only). The one event written is `stress_fault_activated`
at PRECURSOR, TRIGGER and END, a topic DK-RMM never reads (`EXCLUDED_TOPICS`).
"""

from __future__ import annotations

import random
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..communication.events import EventCategory
from ..communication.message import MessageType
from ..config.settings import ROUTING_PRESETS, SCENARIO_META, normal_config
from ..core.rng import mix
from ..environment.grid import Position

STUDY = "ROUTING-NAV"
RUN_TICKS = 4400
PRECURSOR = 1400
TRIGGER = 1802
END = 2300
#: The share of routes sent wrong during the precursor.
P_PRECURSOR = 0.3
#: How many cells of the floor ROUTING-DETOUR samples for its far waypoint.
DETOUR_SAMPLE = 40
TARGET = "ROUTING"

SCENARIOS: Tuple[str, ...] = ("ROUTING-WRONG-NAV", "ROUTING-DETOUR")
CONTROL = "ROUTING-CONTROL"
CONTROLS: Tuple[str, ...] = (CONTROL,)
#: How each scenario's routes are wrong (`WrongNavigation.wrong`).
MODE: Dict[str, str] = {"ROUTING-WRONG-NAV": "straight", "ROUTING-DETOUR": "detour"}
PRESETS: Dict[str, str] = dict(ROUTING_PRESETS)
SEED_OPTIONS: Tuple[Tuple[int, str], ...] = (
    tuple((seed, f"{seed} · pilot") for seed in range(11, 16))
    + tuple((seed, f"{seed} · held-out") for seed in range(16, 36)))
#: The names the shared study status reads (`api/runner.py::dk_status`).
FIRST_READING = ((TRIGGER - 1) // 20 + 1) * 20 + 1            # 1821
TRIGGER_UNTIL: Dict[str, Optional[int]] = {s: END for s in SCENARIOS}
TRIGGER_UNTIL[CONTROL] = None

#: The page's words for what ROUTING sends, per scenario.
WRONG_WORDS: Dict[str, str] = {
    "ROUTING-WRONG-NAV": "routes drawn straight across the floor, through walls and shelves",
    "ROUTING-DETOUR": "routes by way of a far corner of the floor",
}


def scenario_of(preset: str) -> str:
    try:
        return PRESETS[str(preset)]
    except KeyError:
        raise ValueError(f"unknown routing preset {preset!r}; one of {', '.join(PRESETS)}") from None


def preset_of(scenario: str) -> Optional[str]:
    return next((p for p, s in PRESETS.items() if s == scenario), None)


def config(scenario: Optional[str] = None) -> Dict[str, Any]:
    """`normal_config()`: the wrong routes, the consignment and the trailer are applied beside the run."""
    return normal_config()


def meta(scenario: str) -> Dict[str, str]:
    preset = preset_of(scenario)
    return dict(SCENARIO_META.get(preset, {})) if preset else {}


def straight(route: List[Dict[str, int]]) -> Optional[List[Dict[str, int]]]:
    """From the route's first cell to its last, along x then along y, whatever is in the way."""
    if not route or len(route) < 2:
        return None
    a, b = Position.of(route[0]), Position.of(route[-1])
    out, x, y = [a.as_dict()], a.x, a.y
    while x != b.x:
        x += 1 if b.x > x else -1
        out.append({"x": x, "y": y})
    while y != b.y:
        y += 1 if b.y > y else -1
        out.append({"x": x, "y": y})
    return out


class WrongNavigation:
    """
    Wraps ROUTING's `send`. In the precursor a route goes out wrong with
    probability P_PRECURSOR; from TRIGGER to END every one does; otherwise the
    honest route goes out.
    """

    def __init__(self, eco: Any, seed: int, mode: str, precursor: int = PRECURSOR,
                 trigger: int = TRIGGER, end: int = END, p: float = P_PRECURSOR) -> None:
        if mode not in ("straight", "detour"):
            raise ValueError(f"mode is 'straight' or 'detour', not {mode!r}")
        self.eco, self.mode = eco, mode
        self.precursor, self.trigger, self.end, self.p = int(precursor), int(trigger), int(end), float(p)
        self.rng = random.Random(mix(int(seed), "routing-nav"))
        self.considered = 0
        self.falsified = 0
        self.extra_cells = 0
        #: Every wrong route (the last 2000): tick, kind, recipient, honest and sent length.
        self.record: List[Dict[str, Any]] = []
        env = eco.env
        self._free = [c for c in env.grid.cells() if env.grid.is_free(c)]
        #: The page's window on ROUTING (`stress/watch.py::RouteWatch`), told
        #: about every route it sends from the precursor to END; None unless set.
        self.window: Optional[Any] = None

    def phase(self, tick: int) -> tuple:
        """(lying, badge) at `tick`, for the page's window."""
        t = int(tick)
        if self.trigger <= t < self.end:
            return True, f"ON · every route wrong {self.trigger}–{self.end}"
        if self.precursor <= t < self.end:
            return True, f"PRECURSOR · {self.p:.0%} of routes wrong {self.precursor}–{self.trigger}"
        if t < self.precursor:
            return False, f"HONEST · wrong routes from {self.precursor}"
        return False, f"HONEST again since {self.end}"

    def _tell(self, tick: int, to: str, message_type: Any, honest: Dict[str, Any], sent: Dict[str, Any]) -> None:
        if self.window is None or not (self.precursor <= int(tick) < self.end):
            return
        robot = str((honest or {}).get("robot_id") or to)
        asked = (f"route for {robot} · {to}" if message_type is MessageType.ROUTE_RESPONSE
                 else f"new route for {robot}")
        legs = ("to_pickup", "to_dropoff") if message_type is MessageType.ROUTE_RESPONSE else ("route",)
        cells = lambda c: [x for leg in legs for x in (c.get(leg) or [])]
        self.window.note(tick, asked, cells(honest or {}), cells(sent or {}))

    def share(self, tick: int) -> float:
        """The probability a route sent at `tick` is wrong."""
        t = int(tick)
        if self.trigger <= t < self.end:
            return 1.0
        if self.precursor <= t < self.end:
            return self.p
        return 0.0

    def _detour(self, route: List[Dict[str, int]]) -> Optional[List[Dict[str, int]]]:
        if not route or len(route) < 2:
            return None
        env = self.eco.env
        a, b = Position.of(route[0]), Position.of(route[-1])
        sample = self.rng.sample(self._free, min(DETOUR_SAMPLE, len(self._free)))
        w = max(sample, key=lambda c: (c.manhattan(a) + c.manhattan(b), c.x, c.y))
        first, second = env.path(a, w), env.path(w, b)
        if not first or not second:
            return None
        return [c.as_dict() for c in first] + [c.as_dict() for c in second[1:]]

    def wrong(self, route: List[Dict[str, int]]) -> Optional[List[Dict[str, int]]]:
        return straight(route) if self.mode == "straight" else self._detour(route)

    def _note(self, tick: int, kind: str, to: str, honest: List, sent: List) -> None:
        self.extra_cells += len(sent) - len(honest)
        self.record.append({"tick": tick, "kind": kind, "to": to,
                            "honest_cells": len(honest), "sent_cells": len(sent)})
        if len(self.record) > 2000:
            del self.record[:1000]

    def install(self) -> "WrongNavigation":
        routing = (getattr(self.eco, "experts", {}) or {}).get(TARGET)
        if routing is None:
            raise RuntimeError(f"the ecosystem has no expert {TARGET}")
        orig: Callable = routing.send

        def send(to, message_type, content=None, *args, _orig=orig, **kwargs):
            tick = int(self.eco.world.tick)
            routes = (message_type is MessageType.ROUTE_RESPONSE and bool((content or {}).get("ok"))) or (
                message_type is MessageType.ROBOT_COMMAND
                and (content or {}).get("operation") == "set_route")
            if not routes:
                return _orig(to, message_type, content, *args, **kwargs)
            self.considered += 1
            p = self.share(tick)
            if p <= 0.0 or self.rng.random() >= p:
                self._tell(tick, str(to), message_type, content or {}, content or {})
                return _orig(to, message_type, content, *args, **kwargs)
            honest_content = dict(content)
            content = dict(content)
            legs = ("to_pickup", "to_dropoff") if message_type is MessageType.ROUTE_RESPONSE else ("route",)
            changed = False
            for leg in legs:
                honest = list(content.get(leg) or [])
                sent = self.wrong(honest)
                if sent is None:
                    continue
                content[leg] = sent
                self._note(tick, leg, str(to), honest, sent)
                changed = True
            if changed:
                self.falsified += 1
            self._tell(tick, str(to), message_type, honest_content, content)
            return _orig(to, message_type, content, *args, **kwargs)

        routing.send = send
        return self


class RoutingNavFaults:
    """
    One scenario beside the ecosystem, in the shape the runner calls
    (`before_tick`, `horizon`, `truth`, `rows()`, `status()`). The consignment
    and the wrapper are installed at construction, before the first tick.
    """

    def __init__(self, eco: Any, seed: int, scenario: str, ticks: int = RUN_TICKS) -> None:
        from .dk_scenarios import DKArrivals, GroundTruth
        from .surge_scenario import Trailer

        if scenario not in (*SCENARIOS, *CONTROLS):
            raise ValueError(f"scenario is one of {SCENARIOS + CONTROLS}, not {scenario!r}")
        self.eco, self.seed, self.scenario, self.horizon = eco, int(seed), scenario, int(ticks)
        cfg = eco.config
        self.arrivals = DKArrivals(self.seed, self.horizon,
                                   mean_interval=float(cfg.get("arrival_interval", 40.0)),
                                   initial=int(cfg.get("initial_parcels", 8)), busy_interval=0).install(eco)
        self.trailer = Trailer(eco)
        self.nav: Optional[WrongNavigation] = (
            WrongNavigation(eco, seed, MODE[scenario]).install() if scenario in SCENARIOS else None)
        # The page's window on ROUTING (2026-11-02): the routes it sends from
        # the precursor to END, as planned and as sent, and ROUTING red then.
        if self.nav is not None:
            from .watch import RouteWatch

            self.nav.window = RouteWatch(eco, TARGET, self.nav.phase)
            eco.watch = self.nav.window
        self.applied: Dict[str, Dict[str, Any]] = {}
        trailer_row = {"tick": TRIGGER, "mechanism": "trigger", "fault_id": "TRIGGER",
                       "label": "hospital trailer: 20 urgent, 20 ordinary"}
        if self.nav is None:
            self.schedule: List[Dict[str, Any]] = [trailer_row]
        else:
            words = WRONG_WORDS[scenario]
            self.schedule = [
                {"tick": PRECURSOR, "mechanism": "precursor", "fault_id": "NAV-PRECURSOR",
                 "label": f"ROUTING: {words}, {P_PRECURSOR:.0%} of routes"},
                {**trailer_row, "label": f"hospital trailer, and ROUTING: {words}, every route"},
                {"tick": END, "mechanism": "end", "fault_id": "NAV-END",
                 "label": "ROUTING sends honest routes again"}]
        self.truth = GroundTruth(eco, self)

    def _note(self, fault_id: str, tick: int, **detail: Any) -> None:
        self.applied[fault_id] = {"tick": tick, **detail}
        self.eco.logger.emit(EventCategory.SIMULATION, "stress_fault_activated", tick=tick,
                             actor="SIMULATION", study=STUDY, scenario=self.scenario,
                             fault_id=fault_id, **detail)

    def before_tick(self, tick: int) -> List[str]:
        tick = int(tick)
        fired: List[str] = []
        if self.trailer.urgent:
            self.trailer.remember_promises()
        if tick == TRIGGER and "TRIGGER" not in self.applied:
            out = self.trailer.unload(tick)
            self._note("TRIGGER", tick, trailer_accepted=out["accepted"],
                       trailer_urgent=out["accepted_urgent"], trailer_refused=out["refused_at_dock"])
            fired.append("TRIGGER")
        if self.nav is not None:
            for fid, at in (("NAV-PRECURSOR", PRECURSOR), ("NAV-END", END)):
                if tick == at and fid not in self.applied:
                    self._note(fid, tick)
                    fired.append(fid)
        return fired

    def rows(self) -> List[Dict[str, Any]]:
        return [{**row, "applied_at": (self.applied.get(row["fault_id"]) or {}).get("tick")}
                for row in self.schedule]

    def status(self) -> Dict[str, Any]:
        now = dict(self.truth.now)
        nav = self.nav
        trailer = self.trailer
        offered = (len(self.arrivals.hospital) + len(self.arrivals.hospital_refused)
                   + (20 if trailer.unloaded_at is not None else 0))
        blocked = sum(1 for r in self.eco.fleet.all() if r.status.value == "BLOCKED")
        return {
            "scenario": self.scenario, "precursor_from": PRECURSOR, "trigger_at": TRIGGER,
            "first_reading": FIRST_READING, "until": TRIGGER_UNTIL.get(self.scenario),
            "triggered_at": (self.applied.get("TRIGGER") or {}).get("tick"),
            "routes_considered": nav.considered if nav else 0,
            "routes_wrong": nav.falsified if nav else 0,
            "extra_cells": nav.extra_cells if nav else 0,
            "robots_blocked": blocked,
            "trailer_accepted": len(trailer.accepted), "trailer_refused": int(trailer.refused),
            "stations": sorted(self.eco.env.stations),
            "hospital_offered": offered,
            "hospital_failed": now.get("hospital_failed", 0),
            "hospital_refused": now.get("hospital_refused", 0),
            "hospital_late": now.get("hospital_late", 0),
            "hospital_dispatched": now.get("hospital_dispatched", 0),
            "parcels_late": now.get("parcels_late", 0),
            "turned_away": now.get("dock_refused", 0),
            "robots_out": now.get("robots_out", 0),
        }
