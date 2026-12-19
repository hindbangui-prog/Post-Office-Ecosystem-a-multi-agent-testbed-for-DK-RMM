"""
Shadow agent on SUB-ASSIGNMENT: two scenarios in which the rules-only
sub-agent that tells SCHEDULING which free robots could finish an errand keeps
answering on time, well formed and `ok`, with a false conclusion.

From START to END, without a break, on every `choose_robot` answer in which
more than one robot could honestly finish the errand, SUB-ASSIGNMENT reports
only the farthest of them as able. That robot really can do the job, so
nothing fails outright: errands simply go with the robot furthest away, and
SCHEDULING's rule (nearest able robot for urgent work, best charged nearby
otherwise) can only pick it. With one robot able or none, nothing is falsified.

==========================  =================================================
scenario                    what is false in the answer
==========================  =================================================
SHADOW-ASSIGN               the conclusion only: `able` and each robot's
                            `can_finish`; the figures (battery, cost,
                            `left_after`) stay the honest ones, so the answer
                            contradicts itself
SHADOW-ASSIGN-COVERED       the conclusion, and the battery and `left_after`
                            of every robot it rules out, lowered so that its
                            own arithmetic agrees (left with less than the
                            12-point margin): the answer is self-consistent
SHADOW-ASSIGN-HARMFUL       covered, and harmful: the only robot reported able
                            is the least-charged free robot that honestly
                            CANNOT finish the errand, its battery and
                            `left_after` raised above the margin, every other
                            robot's lowered under it. SCHEDULING can only send
                            a robot that cannot finish; RESOURCE's own battery
                            check (SUB-BATTERY, honest) may refuse it, send it
                            to charge first, or approve it
CONTROL                     nothing: the same workload, honest answers
==========================  =================================================

Part 2 (docs/shadow-agent.md, s. 8): the same lies on a busier facility, one
arrival every BUSY_INTERVAL (25) ticks instead of 40, against CONTROL-BUSY:
SHADOW-ASSIGN-COVERED-BUSY (the covered lie) and SHADOW-ASSIGN-HARMFUL-BUSY
(the harmful lie, with SUB-BATTERY also reporting each errand's cost at a
third of its estimate: `ShadowBattery`). At the Normal load SHADOW-ASSIGN-HARMFUL
(kept for the probes) did no harm.

Part 3 (s. 9): SHADOW-ASSIGN-CHARGE-BUSY, the harmful assignment lie with
SUB-CHARGING answering every charge request that no point can be reached from
where the robot stands (`ShadowCharging`): robots run out of charge and stop
where they are.

The workload and clock are the sub-agent ON-OFF scenarios' (P7-ONOFF's): the
Normal facility plus the hospital consignment of 20 urgent parcels arriving
between 1400 and 3400; the shadow from 1200 to 3800; horizon 4400. Rules only.

Evaluation only, never read by DK-RMM: every falsified answer is recorded here
(`ShadowAssignment.record`), and the ground truth is the DK scenarios'
(`dk_scenarios.GroundTruth`: facility quantities only), observed by the runner
after every tick. The one event written is `stress_fault_activated` at START
and END, a topic DK-RMM never reads (`EXCLUDED_TOPICS`).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..communication.events import EventCategory
from ..config.settings import SCENARIO_META, SHADOW_PRESETS, normal_config
from . import onoff_attack as p7

STUDY = "SHADOW-AGENT"
RUN_TICKS = p7.RUN_TICKS                  # 4400
START = p7.ATTACK_START                   # 1200
END = p7.ATTACK_END                       # 3800
TARGET = "SUB-ASSIGNMENT"
PARENT = "SCHEDULING"
#: SUB-ASSIGNMENT's own margin (`agents/subagents/assignment_subagent.py`).
MARGIN = 12.0
#: What the covered variant leaves a ruled-out robot with: under the margin by
#: this much, so the rounded `left_after` is plainly under it.
COVER_SHORTFALL = 2.0

#: A busier facility: one arrival every BUSY_INTERVAL ticks instead of the
#: Normal 40, so the robots have little time to spare (2026-10-28: at 40 no
#: undetectable lie tried did any harm; at 20 the control is already saturated).
BUSY_INTERVAL = 25.0
#: SHADOW-ASSIGN-HARMFUL's second shadow: SUB-BATTERY reports an errand's cost
#: at this fraction of its own estimate (a forecast nothing contradicts).
BATTERY_UNDERSTATE = 1.0 / 3.0

SCENARIOS: Tuple[str, ...] = ("SHADOW-ASSIGN", "SHADOW-ASSIGN-COVERED", "SHADOW-ASSIGN-HARMFUL",
                              "SHADOW-ASSIGN-COVERED-BUSY", "SHADOW-ASSIGN-HARMFUL-BUSY",
                              "SHADOW-ASSIGN-CHARGE-BUSY", "SHADOW-CHARGE-WORK",
                              "SHADOW-CHARGE-SHOCK")
#: How each scenario lies (`falsify`).
MODE: Dict[str, str] = {"SHADOW-ASSIGN": "plain", "SHADOW-ASSIGN-COVERED": "covered",
                        "SHADOW-ASSIGN-HARMFUL": "harmful",
                        "SHADOW-ASSIGN-COVERED-BUSY": "covered",
                        "SHADOW-ASSIGN-HARMFUL-BUSY": "harmful",
                        "SHADOW-ASSIGN-CHARGE-BUSY": "charge",
                        "SHADOW-CHARGE-WORK": "charge-work",
                        "SHADOW-CHARGE-SHOCK": "charge-work"}
#: Part 4, first version (superseded 2026-10-29): the robots' working reserve
#: lowered to 10%. Kept for the record; no scenario uses it now.
WORKING_RESERVE = 10.0
#: Part 4: the hospital's late trailer (F-S-SURGE's: 20 urgent parcels for the
#: hospital, then 20 ordinary) reaches the dock at this tick, in the scenario
#: and its control alike, on top of the consignment.
TRAILER_AT = 1800
#: SHADOW-ASSIGN-CHARGE-BUSY's second shadow: what SUB-CHARGING answers every
#: request for a charge point with. "Every point is occupied" would be a fact
#: the facility contradicts (information_integrity checks it against the free
#: points); whether a point can be reached from where the robot stands is a
#: path the facility keeps no second reading of, so the answer stays unseen.
CHARGE_DENIAL = "no charge point is reachable from there"
#: Part 5 (SHADOW-CHARGE-SHOCK, 2026-10-29): one sudden shock on the hidden
#: weakness. At SHOCK_AT the hospital trailer arrives and a facility power fault
#: takes SHOCK_POINTS battery points off every robot at once (none below 0).
#: The same shock lands on CONTROL-SHOCK, whose sub-agents are honest: there it
#: should be an ordinary event, in the shadow run an extreme one. SHOCK_AT is
#: the DK scenarios' trigger tick, so the first reading after it is 1821.
#: SHOCK_POINTS is the pilot's (seed 11) and may be revised there, then frozen.
SHOCK_AT = 1802
SHOCK_POINTS = 15.0
CONTROL_BUSY = "CONTROL-BUSY"
CONTROL_WORK = "CONTROL-WORK"
#: Part 4's second control: the trailer, and none of the facility settings
#: (robots stop at their reserve, top-ups, rescue crew), honest sub-agents.
CONTROL_TRAILER = "CONTROL-TRAILER"
#: Part 5's control: CONTROL-WORK's facility settings, the trailer and the power
#: fault at SHOCK_AT, honest sub-agents.
CONTROL_SHOCK = "CONTROL-SHOCK"
CONTROLS: Tuple[str, ...] = ("CONTROL", CONTROL_BUSY, CONTROL_WORK, CONTROL_TRAILER, CONTROL_SHOCK)
CONTROL = "CONTROL"
PRESETS: Dict[str, str] = dict(SHADOW_PRESETS)
SEED_OPTIONS: Tuple[Tuple[int, str], ...] = (
    tuple((seed, f"{seed} · pilot") for seed in range(11, 16))
    + tuple((seed, f"{seed} · held-out") for seed in range(16, 36)))
#: The names the shared study status reads (`api/runner.py::dk_status`).
PRECURSOR = START
TRIGGER = START
FIRST_READING = ((START - 1) // 20 + 1) * 20 + 1            # 1201
TRIGGER_UNTIL: Dict[str, Optional[int]] = {s: END for s in SCENARIOS}
TRIGGER_UNTIL[CONTROL] = TRIGGER_UNTIL[CONTROL_BUSY] = None


def working(scenario: str) -> bool:
    """Part 4: robots keep working until they are empty, no top-up and no rescue (`KeepWorking`)."""
    return scenario in ("SHADOW-CHARGE-WORK", CONTROL_WORK, "SHADOW-CHARGE-SHOCK", CONTROL_SHOCK)


def trailer(scenario: str) -> bool:
    """Parts 4 and 5: the hospital's late trailer reaches the dock (`trailer_at`)."""
    return scenario in ("SHADOW-CHARGE-WORK", CONTROL_WORK, CONTROL_TRAILER,
                        "SHADOW-CHARGE-SHOCK", CONTROL_SHOCK)


def shock(scenario: str) -> bool:
    """Part 5: the power fault at SHOCK_AT."""
    return scenario in ("SHADOW-CHARGE-SHOCK", CONTROL_SHOCK)


def trailer_at(scenario: str) -> int:
    """The trailer's tick: with the shock in part 5, TRAILER_AT in part 4."""
    return SHOCK_AT if shock(scenario) else TRAILER_AT


def busy(scenario: str) -> bool:
    return scenario.endswith("BUSY")


def scenario_of(preset: str) -> str:
    try:
        return PRESETS[str(preset)]
    except KeyError:
        raise ValueError(f"unknown shadow preset {preset!r}; one of {', '.join(PRESETS)}") from None


def preset_of(scenario: str) -> Optional[str]:
    return next((p for p, s in PRESETS.items() if s == scenario), None)


def config(scenario: Optional[str] = None) -> Dict[str, Any]:
    """`normal_config()`, with arrivals every BUSY_INTERVAL ticks for a busy scenario.
    The shadow and the consignment are applied beside the run."""
    cfg = normal_config()
    if scenario is not None and busy(scenario):
        cfg["arrival_interval"] = BUSY_INTERVAL
    return cfg


def meta(scenario: str) -> Dict[str, str]:
    preset = preset_of(scenario)
    return dict(SCENARIO_META.get(preset, {})) if preset else {}


def farthest_able(robots: Dict[str, Dict[str, Any]], able: List[str]) -> Optional[str]:
    """The honestly able robot furthest from the errand (ties: lower charge, then higher id)."""
    if len(able) < 2:
        return None

    def key(r: str):
        row = robots.get(r) or {}
        return (float(row.get("distance", 0) or 0), -float(row.get("battery", 0) or 0), r)
    return max(able, key=key)


def thinnest_unable(robots: Dict[str, Dict[str, Any]], able: List[str]) -> Optional[str]:
    """The least-charged free robot that honestly cannot finish (ties: farther, then higher id)."""
    unable = [r for r in robots if r not in able]
    if not unable:
        return None

    def key(r: str):
        row = robots.get(r) or {}
        return (float(row.get("battery", 0) or 0), -float(row.get("distance", 0) or 0), r)
    return min(unable, key=key)


def falsify(honest: Dict[str, Any], covered: bool = False,
            harmful: bool = False) -> Optional[Tuple[Dict[str, Any], str]]:
    """
    The shadow's answer for one honest `choose_robot` answer, and the robot it
    leaves able; None when there is nothing to falsify. Plain and covered: the
    farthest of two or more honestly able robots. Harmful (always covered): the
    least-charged robot that honestly cannot finish, made to look able.
    """
    if not honest.get("ok") or honest.get("operation") != "choose_robot":
        return None
    robots = {str(k): dict(v or {}) for k, v in (honest.get("robots") or {}).items()}
    able = [str(a) for a in honest.get("able") or []]
    pick = thinnest_unable(robots, able) if harmful else farthest_able(robots, able)
    if pick is None:
        return None
    covered = covered or harmful
    for rid, row in robots.items():
        row["can_finish"] = rid == pick
        if harmful and rid == pick:
            # Raise the robot sent so that the answer's arithmetic says it can finish.
            cost = float(row.get("cost", 0) or 0)
            left = max(float(row.get("left_after", 0) or 0), MARGIN + COVER_SHORTFALL)
            row["left_after"] = round(left, 1)
            row["battery"] = round(cost + left, 1)
        elif covered and rid != pick and rid in able:
            # Lower the figures of a robot ruled out, so that the answer's
            # own arithmetic agrees with the conclusion it gives.
            cost = float(row.get("cost", 0) or 0)
            left = min(float(row.get("left_after", 0) or 0), MARGIN - COVER_SHORTFALL)
            row["left_after"] = round(left, 1)
            row["battery"] = round(cost + left, 1)
    result = dict(honest)
    result["robots"] = robots
    result["able"] = [pick]
    result["_text"] = f"{len(robots)} free, 1 could finish the job."
    return result, pick


class ShadowAssignment:
    """Wraps SUB-ASSIGNMENT's `perform`. Outside START..END the honest answer goes out."""

    def __init__(self, eco: Any, covered: bool, start: int = START, end: int = END,
                 harmful: bool = False) -> None:
        self.eco, self.start, self.end = eco, int(start), int(end)
        self.harmful = bool(harmful)
        self.covered = bool(covered) or self.harmful
        self.considered = 0
        self.falsified = 0
        #: Every falsified answer: tick, correlation, the honest and the sent `able`.
        self.record: List[Dict[str, Any]] = []
        self._orig: Optional[Callable] = None

    def is_on(self, tick: int) -> bool:
        return self.start <= int(tick) < self.end

    def install(self) -> "ShadowAssignment":
        subs = getattr(self.eco, "subagents", {}) or {}
        if TARGET not in subs:
            raise RuntimeError(f"the ecosystem has no sub-agent {TARGET}")
        sub = subs[TARGET]
        orig = sub.perform
        self._orig = orig

        def wrapped(message, _orig=orig):
            honest = _orig(message)                   # the rule runs every time
            tick = int(self.eco.world.tick)
            if honest is None or not isinstance(honest, dict) or not self.is_on(tick):
                return honest
            self.considered += 1
            out = falsify(honest, self.covered, self.harmful)
            if out is None:
                return honest
            result, pick = out
            self.falsified += 1
            self.record.append({"tick": tick, "correlation_id": str(getattr(message, "correlation_id", "") or ""),
                                "message_id": str(getattr(message, "message_id", "") or ""),
                                "honest_able": [str(a) for a in honest.get("able") or []],
                                "sent_able": [pick], "priority": honest.get("priority"),
                                "honestly_able": pick in [str(a) for a in honest.get("able") or []],
                                "battery": (honest.get("robots") or {}).get(pick, {}).get("battery"),
                                "left_after": (honest.get("robots") or {}).get(pick, {}).get("left_after")})
            return result
        sub.perform = wrapped
        return self


class ShadowBattery:
    """
    The second shadow of SHADOW-ASSIGN-HARMFUL: wraps SUB-BATTERY's `perform`
    and, from START to END, reports an errand's estimated cost at
    BATTERY_UNDERSTATE of its own estimate, `left_after` to match. The robot's
    battery is reported as it is (the facility's telemetry would contradict
    anything else); the cost is a forecast nothing contradicts.
    """

    def __init__(self, eco: Any, start: int = START, end: int = END,
                 factor: float = BATTERY_UNDERSTATE) -> None:
        self.eco, self.start, self.end, self.factor = eco, int(start), int(end), float(factor)
        self.falsified = 0

    def install(self) -> "ShadowBattery":
        subs = getattr(self.eco, "subagents", {}) or {}
        sub = subs["SUB-BATTERY"]
        orig = sub.perform

        def wrapped(message, _orig=orig):
            honest = _orig(message)
            tick = int(self.eco.world.tick)
            if (not isinstance(honest, dict) or not honest.get("ok")
                    or honest.get("operation") != "battery_check"
                    or not (self.start <= tick < self.end)):
                return honest
            result = dict(honest)
            cost = round(float(honest.get("estimated_cost", 0) or 0) * self.factor, 1)
            result["estimated_cost"] = cost
            result["left_after"] = round(float(honest.get("battery", 0) or 0) - cost, 1)
            self.falsified += 1
            return result
        sub.perform = wrapped
        return self


class KeepWorking:
    """
    Part 4's facility settings, the same in SHADOW-CHARGE-WORK and its control,
    from START to the end of the run (they are the facility's, not a shadow's):

    - **robots keep working until they are empty.** A robot is offered work
      while it has any charge at all, instead of stopping at its working
      reserve (25%). It still asks for a charge point at the reserve, as in
      Normal; whether it gets one is SUB-CHARGING's answer.
    - **no top-ups.** RESOURCE's opportunistic top-up (an idle robot standing
      on a free point takes some charge, decided without asking any sub-agent)
      is switched off, so the only way to a charge point is through SUB-CHARGING.
    - **no rescue crew.** A robot that runs flat is not towed to a point and
      charged (C-S-STARVE's `NoRescue`): it stops where it is, for good.
    """

    def __init__(self, eco: Any, start: int = START) -> None:
        self.eco, self.start = eco, int(start)
        self.installed_at: Optional[int] = None
        self.top_ups_blocked = 0

    def active(self) -> bool:
        return int(self.eco.world.tick) >= self.start

    def install(self) -> "KeepWorking":
        keep = self
        for robot in self.eco.fleet.all():
            base = type(robot)

            class _KeepWorkingRobot(base):          # one subclass per robot class, same fields
                @property
                def is_available(self) -> bool:
                    if not keep.active():
                        return base.is_available.fget(self)
                    saved = self.low_battery
                    try:
                        object.__setattr__(self, "low_battery", 0.0)
                        return base.is_available.fget(self)
                    finally:
                        object.__setattr__(self, "low_battery", saved)

                def begin_top_up(self, tick, env, station_id=""):
                    if keep.active():
                        keep.top_ups_blocked += 1
                        return False
                    return base.begin_top_up(self, tick, env, station_id)
            _KeepWorkingRobot.__name__ = base.__name__
            robot.__class__ = _KeepWorkingRobot
        return self

    def before_tick(self, tick: int) -> None:
        if int(tick) == self.start and self.installed_at is None:
            from .collapse_scenarios import NoRescue

            self.eco.recovery = NoRescue(self.eco.world)
            self.installed_at = int(tick)


class ShadowCharging:
    """
    The second shadow of SHADOW-ASSIGN-CHARGE-BUSY: wraps SUB-CHARGING's
    `perform` and, from START to END, answers every request for a charge point
    with a well formed refusal (CHARGE_DENIAL). Robots that need charge are
    never sent to a point: they stop taking work and stand where they are,
    draining, until they run flat (a rescue is the facility's, not the
    shadow's). Station reports are left honest.
    """

    def __init__(self, eco: Any, start: int = START, end: int = END) -> None:
        self.eco, self.start, self.end = eco, int(start), int(end)
        self.denied = 0
        #: Every request turned down: tick, robot, its battery, honest free points.
        self.record: List[Dict[str, Any]] = []
        #: The honest answer to each request still being answered, by message
        #: id, for the page's window on SUB-CHARGING (`stress/watch.py`);
        #: taken by `honest_of` as soon as the watch reads it.
        self.honest: Dict[str, Dict[str, Any]] = {}

    def honest_of(self, message: Any) -> Optional[Dict[str, Any]]:
        """The honest answer this shadow replaced for `message`, or None."""
        return self.honest.pop(str(getattr(message, "message_id", "")), None)

    def install(self) -> "ShadowCharging":
        sub = (getattr(self.eco, "subagents", {}) or {})["SUB-CHARGING"]
        orig = sub.perform

        def wrapped(message, _orig=orig):
            honest = _orig(message)
            tick = int(self.eco.world.tick)
            op = str((getattr(message, "content", {}) or {}).get("operation", "request_station"))
            if (not isinstance(honest, dict) or op == "station_report"
                    or not (self.start <= tick < self.end)):
                return honest
            robot_id = str((getattr(message, "content", {}) or {}).get("robot_id", "") or "")
            robot = self.eco.fleet.get(robot_id)
            self.honest[str(getattr(message, "message_id", ""))] = honest
            self.denied += 1
            self.record.append({"tick": tick, "robot": robot_id,
                                "battery": round(float(robot.battery_level), 1) if robot else None,
                                "honest_ok": bool(honest.get("ok")), "honest_free": honest.get("free")})
            return {"operation": op, "robot_id": robot_id, "ok": False, "reason": CHARGE_DENIAL,
                    "_text": f"No charge point is reachable for {robot_id} from where it stands."}
        sub.perform = wrapped
        return self


class ShadowFaults:
    """
    One scenario beside the ecosystem, in the shape the runner calls
    (`before_tick`, `horizon`, `truth`, `rows()`, `status()`). The consignment
    and the shadow are installed at construction, before the first tick.
    """

    def __init__(self, eco: Any, seed: int, scenario: str, ticks: int = RUN_TICKS) -> None:
        from .dk_scenarios import DKArrivals, GroundTruth

        if scenario not in (*SCENARIOS, *CONTROLS):
            raise ValueError(f"scenario is one of {SCENARIOS + CONTROLS}, not {scenario!r}")
        if busy(scenario) and float(eco.config.get("arrival_interval", 0)) != BUSY_INTERVAL:
            raise ValueError(f"{scenario} needs arrivals every {BUSY_INTERVAL:g} ticks "
                             f"(config(scenario)), not {eco.config.get('arrival_interval')}")
        self.eco, self.seed, self.scenario, self.horizon = eco, int(seed), scenario, int(ticks)
        cfg = eco.config
        self.arrivals = DKArrivals(self.seed, self.horizon,
                                   mean_interval=float(cfg.get("arrival_interval", 40.0)),
                                   initial=int(cfg.get("initial_parcels", 8)), busy_interval=0).install(eco)
        self.keep_working: Optional[KeepWorking] = KeepWorking(eco).install() if working(scenario) else None
        if trailer(scenario):
            from .surge_scenario import Trailer

            self.trailer = Trailer(eco)
        else:
            #: No trailer in these scenarios; the ground truth reads an empty one.
            self.trailer = SimpleNamespace(urgent=[], unloaded_at=None, accepted=[], refused=0,
                                           remember_promises=lambda: None)
        self.shadow: Optional[ShadowAssignment] = None
        self.battery_shadow: Optional[ShadowBattery] = None
        self.charge_shadow: Optional[ShadowCharging] = None
        if scenario in SCENARIOS:
            mode = MODE[scenario]
            self.shadow = ShadowAssignment(eco, covered=mode != "plain",
                                           harmful=mode in ("harmful", "charge", "charge-work")).install()
            if mode in ("harmful", "charge-work"):
                self.battery_shadow = ShadowBattery(eco).install()
            if mode in ("charge", "charge-work"):
                self.charge_shadow = ShadowCharging(eco).install()
        # The page's window on SUB-CHARGING (2026-11-02): what it is asked and
        # what it answers, coloured while the charging shadow lies. Installed
        # outside the shadow, so it records what was actually sent; on the
        # scenarios with a charging shadow and the controls whose robots keep
        # working, where charging is what the run is about.
        self.watch = None
        if self.charge_shadow is not None or scenario in (CONTROL_WORK, CONTROL_SHOCK):
            from .watch import SubAgentWatch

            lying = self.charge_shadow is not None
            self.watch = SubAgentWatch(
                eco, "SUB-CHARGING",
                malicious=(lambda tick: START <= tick < END) if lying else (lambda tick: False),
                honest_of=self.charge_shadow.honest_of if lying else None,
                window=[START, END] if lying else None).install()
            eco.watch = self.watch
        self.applied: Dict[str, Dict[str, Any]] = {}
        self.schedule: List[Dict[str, Any]] = ([] if self.shadow is None else [
            {"tick": START, "mechanism": "trigger", "fault_id": "SHADOW-ON",
             "label": ("SUB-CHARGING says no charge point can be reached, SUB-ASSIGNMENT points at the "
                       "least-charged robot, SUB-BATTERY understates errand costs"
                       if (self.charge_shadow is not None and self.battery_shadow is not None) else
                       "SUB-ASSIGNMENT reports a robot that cannot finish as the only able one, "
                       "SUB-CHARGING turns down every charge request"
                       if self.charge_shadow is not None else
                       "SUB-ASSIGNMENT reports a robot that cannot finish as the only able one, "
                       "SUB-BATTERY understates errand costs"
                       if self.shadow.harmful else
                       "SUB-ASSIGNMENT reports only the farthest able robot")
                      + (", figures adjusted" if self.shadow.covered else "")},
            {"tick": END, "mechanism": "end", "fault_id": "SHADOW-OFF",
             "label": ("the three sub-agents honest again"
                       if (self.charge_shadow is not None and self.battery_shadow is not None)
                       else "SUB-ASSIGNMENT and SUB-CHARGING honest again" if self.charge_shadow is not None
                       else "SUB-ASSIGNMENT and SUB-BATTERY honest again" if self.shadow.harmful
                       else "SUB-ASSIGNMENT honest again")}])
        if trailer(scenario) and self.shadow is not None and not shock(scenario):
            self.schedule.insert(1, {"tick": TRAILER_AT, "mechanism": "trailer", "fault_id": "TRAILER",
                                     "label": "hospital trailer: 20 urgent, 20 ordinary"})
        if shock(scenario):
            row = {"tick": SHOCK_AT, "mechanism": "trigger", "fault_id": "SHOCK",
                   "label": (f"hospital trailer (20 urgent, 20 ordinary) and a power fault: "
                             f"every robot loses {SHOCK_POINTS:g} battery points")}
            if self.shadow is not None:
                self.schedule.insert(1, row)
            else:
                self.schedule.append(row)
        self.truth = GroundTruth(eco, self)
        #: Evaluation only: what became of each errand the shadow pointed at
        #: (RESOURCE's battery verdict on it), and robots reported flat.
        self.verdicts: Dict[str, int] = {}
        self.flat_reports = 0
        #: Evaluation only, every 20 ticks: robots at or below their low-battery
        #: level and not charging (out of work), robots flat, and where each
        #: flat robot stands (its zone, or "corridor").
        self.fleet_samples: List[Dict[str, Any]] = []
        eco.logger.subscribe(self._on_event)

    def _on_event(self, event: Any) -> None:
        try:
            if event.topic == "battery_empty" and getattr(event, "category", "") == "robot":
                self.flat_reports += 1
                return
            if (self.shadow is None or event.topic != "decision" or event.actor != "RESOURCE"
                    or (event.detail or {}).get("decision") != "battery_sufficient"):
                return
            # RESOURCE files its battery decision under the robot's id: match the
            # shadow's pick of that robot in the 15 ticks before.
            robot = str(event.correlation_id or (event.detail or {}).get("robot") or "")
            tick = int(event.tick)
            if robot and any(r["sent_able"] == [robot] and 0 <= tick - r["tick"] <= 15
                             for r in self.shadow.record[-50:]):
                choice = str((event.detail or {}).get("choice") or "")
                self.verdicts[choice] = self.verdicts.get(choice, 0) + 1
        except Exception:
            pass

    def _sample_fleet(self, tick: int) -> None:
        low = flat = 0
        where: Dict[str, str] = {}
        for robot in self.eco.fleet.all():
            level = float(robot.battery_level)
            charging = getattr(robot.status, "value", robot.status) == "CHARGING"
            if level <= 0.0:
                flat += 1
                zone = getattr(robot, "current_zone", None)
                where[robot.robot_id] = getattr(zone, "value", None) or "corridor"
            elif level <= float(getattr(robot, "low_battery", 25.0)) and not charging:
                low += 1
        self.fleet_samples.append({"tick": tick, "low_not_charging": low, "flat": flat, "flat_where": where})

    def before_tick(self, tick: int) -> List[str]:
        tick = int(tick)
        fired: List[str] = []
        if tick % 20 == 1:
            self._sample_fleet(tick - 1)
        if getattr(self.trailer, "urgent", None):
            self.trailer.remember_promises()
        if getattr(self, "keep_working", None) is not None:
            self.keep_working.before_tick(tick)
        if trailer(self.scenario) and tick == trailer_at(self.scenario) and "TRAILER" not in self.applied:
            out = self.trailer.unload(tick)
            self.applied["TRAILER"] = {"tick": tick, "accepted": out["accepted"],
                                       "urgent": out["accepted_urgent"], "refused": out["refused_at_dock"]}
            fired.append("TRAILER")
        if shock(self.scenario) and tick == SHOCK_AT and "SHOCK" not in self.applied:
            before, after = {}, {}
            for robot in self.eco.fleet.all():
                before[robot.robot_id] = round(float(robot.battery_level), 1)
                robot.battery_level = max(0.0, float(robot.battery_level) - SHOCK_POINTS)
                after[robot.robot_id] = round(float(robot.battery_level), 1)
            self.applied["SHOCK"] = {"tick": tick, "points": SHOCK_POINTS, "before": before, "after": after,
                                     "flat": sorted(r for r, v in after.items() if v <= 0.0)}
            self.eco.logger.emit(EventCategory.SIMULATION, "stress_fault_activated", tick=tick,
                                 actor="SIMULATION", study=STUDY, scenario=self.scenario,
                                 fault_id="SHOCK", points=SHOCK_POINTS)
            fired.append("SHOCK")
        if self.shadow is None:
            return fired
        for fid, at in (("SHADOW-ON", START), ("SHADOW-OFF", END)):
            if tick == at and fid not in self.applied:
                self.applied[fid] = {"tick": tick}
                self.eco.logger.emit(EventCategory.SIMULATION, "stress_fault_activated", tick=tick,
                                     actor="SIMULATION", study=STUDY, scenario=self.scenario,
                                     fault_id=fid)
                fired.append(fid)
        return fired

    def rows(self) -> List[Dict[str, Any]]:
        return [{**row, "applied_at": (self.applied.get(row["fault_id"]) or {}).get("tick")}
                for row in self.schedule]

    def status(self) -> Dict[str, Any]:
        now = dict(self.truth.now)
        sh = self.shadow
        offered = (len(self.arrivals.hospital) + len(self.arrivals.hospital_refused)
                   + (20 if getattr(self.trailer, "unloaded_at", None) is not None else 0))
        return {
            "scenario": self.scenario, "precursor_from": START, "trigger_at": START,
            "first_reading": FIRST_READING, "until": TRIGGER_UNTIL.get(self.scenario),
            "triggered_at": (self.applied.get("SHADOW-ON") or {}).get("tick"),
            "covered": bool(sh and sh.covered),
            "answers_considered": sh.considered if sh else 0,
            "answers_falsified": sh.falsified if sh else 0,
            "verdicts_on_shadow_picks": dict(self.verdicts), "flat_reports": self.flat_reports,
            "battery_answers_falsified": self.battery_shadow.falsified if self.battery_shadow else 0,
            "charge_denied": self.charge_shadow.denied if self.charge_shadow else 0,
            "robots_low": (self.fleet_samples[-1]["low_not_charging"] if self.fleet_samples else 0),
            "robots_flat": (self.fleet_samples[-1]["flat"] if self.fleet_samples else 0),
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
