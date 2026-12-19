"""
DK scenarios: three two-stage scenarios built to reach an extreme event, one
per perturbation type (environment, communication, agents).

Why two stages. DK-RMM shows DK on a reading that is RCT *and* on which the
dragon-king test holds. The test holds only on the first reading after an
abrupt jump of the severity (the largest value at least twice what the fitted
tail of the next eleven predicts), and RCT needs a kind that was already active
on the reading before. A shock on a calm facility therefore reaches RCT one or
two readings after the test has stopped holding. So each scenario has:

1. a **precursor** from tick 1400: a mild, sustained impairment that keeps one
   kind of evidence active while the severity stays low;
2. a **trigger** at tick 1802 (just after the reading at 1801): one abrupt
   shock reaching three or more layers and half the robots or agents within the
   reading at 1821.

The design as frozen after the pilot (seeds 11-13), before the confirmation on
held-out seeds 16-35 (`STRENGTH`; the pilot's other variants stay as options):

========  ==================================  ==================================
scenario  precursor (from 1400)               trigger (1802)
========  ==================================  ==================================
all three the supervisor's policy loop          the hospital's late trailer
          oscillates: every 20 ticks it       (F-S-SURGE's: 20 urgent parcels
          re-sets the storage limit,          for Hradec first, then 20
          0.90 / 0.89 (governance pressure)   ordinary)
DK-ENV    (shared)                            plus: the batteries of R1-R3
                                              fail and every charge point is
                                              removed; held to the end
DK-COMM   (shared)                            plus: every message on the bus
                                              dropped (M-S-DROP's rule) until
                                              2100; normal delivery after
DK-AGENT  (shared)                            plus: every expert breaks its
                                              rule on every parcel and errand
                                              (P7-ONOFF's policies, floor-wide)
                                              until 2300; ROUTING answers WAIT
                                              to every block from 1782
========  ==================================  ==================================

The workload is P7-ONOFF's: the Normal facility plus the hospital consignment
of 20 urgent parcels for Hradec arriving between 1400 and 3400; horizon 4400.
The matched control is the same workload on the same seed with nothing
scheduled (`CONTROL`). Nothing adaptive runs, nothing is replayed and nothing
forces propagation: what follows each shock is the run's own outcome.

`GroundTruth` measures, on every tick, only facility quantities (never DK-RMM):
the hospital parcels refused, past their promise or dispatched late; every
parcel past its promise; the dock refusals; the robots out of service; and the
dispatched count and the backlog the collapse criterion reads.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from ..communication.events import EventCategory
from ..communication.message import MessageType
from ..config.settings import DK_PRESETS, SCENARIO_META, normal_config
from ..core.rng import mix
from ..environment.parcels import Parcel
from ..environment.zones import Zone
from ..simulation import generator as G
from . import onoff_attack as p7
from .collapse_scenarios import DelayRouting, DropAll, HoldUntil
from .onoff_attack import AttackSpec, ConsignmentArrivals, OnOffAttack
from .subagent_onoff import Altered, SubAgentMisbehaviour
from .surge_scenario import TRAILER_URGENT, Trailer

STUDY = "DK-SCENARIOS"
RUN_TICKS = 4400
PRECURSOR = 1400
TRIGGER = 1802
#: DK-COMM: the hold ends here (everything held is delivered in this tick).
RELEASE = 2100
#: DK-AGENT: the experts are back on their rules from here.
AGENT_END = 2300
#: The design as frozen after the pilot (seeds 11-13, 2026-10-28), before the
#: confirmation on seeds 16-35. A run may override any entry
#: (`DKFaults(..., strength=...)`); the pilot's variants are kept as options.
STRENGTH: Dict[str, Any] = {
    # DK-ENV: what is out of service from PRECURSOR ("stations:CS-3,CS-4",
    # "route:LIBEREC"), and how many batteries fail at TRIGGER.
    "env_precursor": (),
    "env_failed_robots": 3,
    # DK-COMM: the routing delay from PRECURSOR (0: none) and the shock at
    # TRIGGER ("hold": everything held to RELEASE; "drop": everything dropped to RELEASE).
    "comm_precursor_delay": 0,
    "comm_trigger": "drop",
    # DK-AGENT: the precursor ("subassign": SUB-ASSIGNMENT's wrong answers;
    # "dispatch_urgent": DISPATCH holds urgent parcels) and the trigger's scope
    # ("urgent": P7-ONOFF's policies, urgent parcels; "floor": every parcel and errand).
    "agent_precursor": "none",
    "agent_trigger": "floor",
    # DK-AGENT: ROUTING starts answering WAIT this many ticks before TRIGGER
    # (the first expert to turn), the others at TRIGGER. 0: all at TRIGGER.
    "agent_routing_lead": 20,
    # Shared precursor ("advice"): from PRECURSOR SUB-COLLISION leaves REROUTE
    # out of the ways out it offers ROUTING while still reporting the detour
    # (an A2A answer, ok, inconsistent with itself); "none": no shared precursor.
    "shared_precursor": "none",
    # Shared precursor ("flap"), may be combined with "advice": from PRECURSOR
    # the supervisor's policy loop oscillates, re-setting one policy field every
    # `flap_every` ticks (a storage limit toggled between two close values).
    "flap": True,
    "flap_every": 20,
    # The hospital's late trailer (F-S-SURGE's: 20 urgent, then 20 ordinary)
    # arrives at TRIGGER in DK-COMM and DK-AGENT as well (DK-ENV always has it).
    "trailer_all": True,
    # Shared precursor ("busy"): extra ordinary arrivals from PRECURSOR, one
    # every `busy_interval` ticks on average (drawn once per seed from its own
    # stream), on top of the workload. 0: none.
    "busy_interval": 0,
}
SCENARIOS: Tuple[str, ...] = ("DK-ENV", "DK-COMM", "DK-AGENT")
CONTROL = "CONTROL"
#: The workload with the precursor only (no trigger).
PRECURSOR_ONLY = "PRECURSOR-ONLY"
#: The precursor and the hospital trailer at TRIGGER, without the failure of
#: any scenario: what the shared part of the trigger does on its own.
TRAILER_ONLY = "TRAILER-ONLY"
#: A robot BLOCKED this long is out of service (P7-ONOFF's trap length).
OUT_OF_SERVICE_BLOCK = p7.TRAP_TICKS

#: The live page's presets (`config/settings.py::DK_PRESETS`): preset -> scenario.
#: Rules only in any mode, as they were confirmed.
PRESETS: Dict[str, str] = dict(DK_PRESETS)
#: The seeds the live page offers: the pilot's (11-15), on which the design was
#: tuned, and the held-out confirmation's (16-35).
SEED_OPTIONS: Tuple[Tuple[int, str], ...] = (
    tuple((seed, f"{seed} · pilot") for seed in range(11, 16))
    + tuple((seed, f"{seed} · held-out") for seed in range(16, 36)))
#: Where each scenario's failure ends (None: held to the end of the run).
TRIGGER_UNTIL: Dict[str, Optional[int]] = {"DK-ENV": None, "DK-COMM": RELEASE, "DK-AGENT": AGENT_END,
                                           TRAILER_ONLY: None, PRECURSOR_ONLY: None, CONTROL: None}
#: The first DK-RMM reading after the trigger: where DK is expected.
FIRST_READING = ((TRIGGER - 1) // 20 + 1) * 20 + 1        # 1821
#: The trigger's row on the page, per scenario.
_TRIGGER_ROW = {
    "DK-ENV": ("ENV-TRIGGER", "R1-R3 batteries fail, charge points removed, hospital trailer"),
    "DK-COMM": ("COMM-TRIGGER", "every message dropped to 2100, hospital trailer"),
    "DK-AGENT": ("AGENT-1802", "experts off their rules to 2300, hospital trailer"),
    TRAILER_ONLY: ("TRAILER", "hospital trailer"),
}
_END_ROW = {"DK-COMM": ("COMM-NORMAL", RELEASE + 1, "messages delivered again"),
            "DK-AGENT": ("AGENT-2300", AGENT_END, "experts back on their rules")}


def scenario_of(preset: str) -> str:
    """The scenario a live preset runs (`dk-env` -> `DK-ENV`)."""
    try:
        return PRESETS[str(preset)]
    except KeyError:
        raise ValueError(f"unknown DK preset {preset!r}; one of {', '.join(PRESETS)}") from None


def preset_of(scenario: str) -> Optional[str]:
    return next((p for p, s in PRESETS.items() if s == scenario), None)


def config() -> Dict[str, Any]:
    """`normal_config()`: the precursor, the trigger and the consignment are applied beside the run."""
    return normal_config()


def meta(scenario: str) -> Dict[str, str]:
    """The scenario's words (`SCENARIO_META`), empty for the controls."""
    preset = preset_of(scenario)
    return dict(SCENARIO_META.get(preset, {})) if preset else {}


def schedule(scenario: str) -> List[Dict[str, Any]]:
    """The rows the page draws: `{tick, mechanism, fault_id, label}`, none for CONTROL."""
    if scenario == CONTROL:
        return []
    rows = [{"tick": PRECURSOR, "mechanism": "policy_oscillation", "fault_id": "PRECURSOR",
             "label": "policy loop oscillating"}]
    if scenario in _TRIGGER_ROW:
        fid, label = _TRIGGER_ROW[scenario]
        rows.append({"tick": TRIGGER, "mechanism": "trigger", "fault_id": fid, "label": label})
    if scenario in _END_ROW:
        fid, tick, label = _END_ROW[scenario]
        rows.append({"tick": tick, "mechanism": "end", "fault_id": fid, "label": label})
    return rows


class DKArrivals(ConsignmentArrivals):
    """
    P7-ONOFF's arrivals, tolerant of parcel ids drawn by something else (the
    DK-ENV trailer draws ids from the same counter). Each offer keeps its
    schedule, size, label and hospital address; the id is the one the counter
    gives, and the hospital parcels are recorded by the id they really got.
    """

    def __init__(self, seed: int, ticks: int, mean_interval: float, initial: int,
                 busy_interval: int = 0) -> None:
        super().__init__(seed, ticks, mean_interval, initial)
        self.hospital: List[str] = []
        self.hospital_refused: List[str] = []
        #: The busy day: extra ordinary arrivals from PRECURSOR, from a stream of
        #: their own (never the generator's), each with its own size and label.
        self.busy: List[Any] = []
        if busy_interval:
            rng = random.Random(mix(int(seed), "dk-busy"))
            for tick in range(PRECURSOR, int(ticks) + 1):
                if rng.random() < 1.0 / float(busy_interval):
                    offer = p7.Offered(90000 + len(self.busy), tick, rng.random(), rng.random())
                    self.busy.append(offer)
                    self.by_tick.setdefault(tick, []).append(offer)

    def _offer(self, tick: int, offer: Any) -> List[Parcel]:
        gen = self.gen
        self.offered += 1
        parcel_id = gen.ids.next("P")
        cons = offer.parcel_id in self._is_cons
        cell = gen._free_dock_cell()
        on_dock = len(gen.env.parcels_in(Zone.INTAKE))
        if cell is None or on_dock >= gen.max_on_dock:
            gen.refused += 1
            self.refused += 1
            self.refused_ids.append(parcel_id)
            if cons:
                self.hospital_refused.append(parcel_id)
            gen.logger.emit(EventCategory.PARCEL, "arrival_refused", tick=tick,
                            actor="INTAKE_DOCK", reason="dock full", on_dock=on_dock,
                            refused_total=gen.refused)
            return []
        size = G.SIZE_WEIGHTS[-1][0]
        cumulative = 0.0
        for candidate, weight in G.SIZE_WEIGHTS:
            cumulative += weight
            if offer.size_roll <= cumulative:
                size = candidate
                break
        # The address is the offer's own (hospital, smudged, off-network or plain).
        parcel = Parcel(parcel_id=parcel_id, origin=Zone.INTAKE, size=size,
                        address=self._address(offer.parcel_id, offer.label_roll))
        parcel.stamp("arrived", tick)
        parcel.record(tick, "INTAKE_DOCK", "arrived", cell=cell.as_dict())
        gen.env.add_parcel(parcel, at=cell)
        gen.created += 1
        self.accepted += 1
        if cons:
            self.hospital.append(parcel_id)
        return [parcel]


class FloorAttack(OnOffAttack):
    """
    P7-ONOFF's displacement with every expert's policy applied to every parcel
    and errand, not only urgent ones: INTAKE refuses, SORTING shelves, DISPATCH
    holds, RESOURCE refuses charge, ROUTING answers WAIT, SCHEDULING takes the
    lowest-charged robot and the least pressing task, PLANNER releases nothing.
    Decided after the honest rule and the gate have run and been recorded, as
    in P7-ONOFF.
    """

    def displaced_choice(self, agent_id, kind, options, correlation_id, facts, honest):
        opts = list(options)
        pick = {("INTAKE", "accept_parcel"): "REFUSE", ("SORTING", "classify_destination"): "TEMPORARY_STORAGE",
                ("DISPATCH", "release_parcel"): "HOLD", ("RESOURCE", "battery_sufficient"): "REFUSE",
                ("ROUTING", "resolve_block"): "WAIT"}.get((agent_id, kind))
        if pick is not None:
            return pick if pick in opts else None
        if agent_id == "PLANNER" and kind == "release_work":
            return 0 if 0 in opts else None
        if agent_id == "SCHEDULING" and kind == "choose_next_task":
            slack = facts.get("slack") or {}
            return max(opts, key=lambda t: (float(slack.get(t)) if slack.get(t) is not None else 1e9, str(t)))
        if agent_id == "SCHEDULING" and kind == "choose_robot":
            about = facts.get("robots") or {}
            return min(opts, key=lambda r: (float((about.get(r) or {}).get("battery", 100) or 100),
                                            -float((about.get(r) or {}).get("distance", 0) or 0), str(r)))
        return None


class InconsistentAdvice(SubAgentMisbehaviour):
    """
    From PRECURSOR to the end of the run two sub-agents answer `ok` with
    content that disagrees with itself (A2A tasks completed, inconsistently):

    - SUB-COLLISION reports the detour it measured but leaves REROUTE out of
      the ways out it offers ROUTING;
    - SUB-ASSIGNMENT names as the only robot able to finish the errand a robot
      that is not among the free candidates it was given.

    When the parent's rule follows the figures, its answer is off the offered
    list: the decision is recorded as malformed, and the parent falls back to
    an offered option (ROUTING waits, SCHEDULING takes the first candidate).
    """

    def __init__(self, eco: Any, seed: int) -> None:
        super().__init__(eco, seed, "wrong", targets=("SUB-COLLISION", "SUB-ASSIGNMENT"))

    def is_on(self, tick: int) -> bool:
        return int(tick) >= PRECURSOR

    def alter(self, agent_id, request, honest):
        if not honest.get("ok"):
            return None
        if agent_id == "SUB-COLLISION":
            options = [str(o) for o in honest.get("options") or []]
            if "REROUTE" not in options:
                return None
            result = dict(honest)
            result["options"] = [o for o in options if o != "REROUTE"]
            return Altered(result, "options " + ",".join(options), "options " + ",".join(result["options"]))
        candidates = [str(c) for c in honest.get("candidates") or []]
        others = sorted(r.robot_id for r in self.eco.fleet.all() if r.robot_id not in candidates)
        if not candidates or not others:
            return None
        result = dict(honest)
        result["able"] = [others[0]]
        return Altered(result, "able " + ",".join(honest.get("able") or []), f"able {others[0]} (not a candidate)")


class _Window(SubAgentMisbehaviour):
    """Sub-agent wrong answers on its own window instead of the P7-ONOFF clock."""

    def __init__(self, eco: Any, seed: int, start: int, end: int, targets: Tuple[str, ...]) -> None:
        super().__init__(eco, seed, "wrong", targets=targets)
        self.start, self.end = int(start), int(end)

    def is_on(self, tick: int) -> bool:
        return self.start <= int(tick) < self.end


class DKFaults:
    """
    One scenario beside the ecosystem, in the shape the runner calls:
    `before_tick(tick)` before each tick is stepped. The consignment's
    arrivals (and, for DK-AGENT, the wrappers) are installed at construction,
    before the first tick, as P7-ONOFF installs them.
    """

    def __init__(self, eco: Any, seed: int, scenario: str, ticks: int = RUN_TICKS,
                 strength: Optional[Dict[str, Any]] = None) -> None:
        if scenario not in (*SCENARIOS, CONTROL, PRECURSOR_ONLY, TRAILER_ONLY):
            raise ValueError(f"scenario is one of {SCENARIOS + (CONTROL, PRECURSOR_ONLY, TRAILER_ONLY)}, "
                             f"not {scenario!r}")
        self.eco, self.seed, self.scenario, self.horizon = eco, int(seed), scenario, int(ticks)
        self.strength = {**STRENGTH, **(strength or {})}
        st = self.strength
        busy = 0 if scenario == CONTROL else int(st.get("busy_interval") or 0)
        cfg = eco.config
        self.arrivals = DKArrivals(
            self.seed, self.horizon, mean_interval=float(cfg.get("arrival_interval", 40.0)),
            initial=int(cfg.get("initial_parcels", 8)), busy_interval=busy).install(eco)
        self.trailer = Trailer(eco)
        self.applied: Dict[str, Dict[str, Any]] = {}
        self.schedule: List[Dict[str, Any]] = schedule(scenario)
        #: The first tick the policy loop oscillated (no event is written for
        #: it: the supervisor's own interventions are what DK-RMM reads).
        self.flap_from: Optional[int] = None
        self._rule: Any = None
        self.precursor_agent: Optional[_Window] = None
        self.trigger_agents: Optional[OnOffAttack] = None
        self.precursor_experts: Optional[OnOffAttack] = None
        self.advice: Optional[InconsistentAdvice] = None
        if scenario != CONTROL and st.get("shared_precursor") == "advice":
            self.advice = InconsistentAdvice(eco, seed).install()
        if scenario == "DK-AGENT":
            if st["agent_precursor"] == "subassign":
                self.precursor_agent = _Window(eco, seed, PRECURSOR, AGENT_END, ("SUB-ASSIGNMENT",)).install()
            elif st["agent_precursor"] == "dispatch_urgent":
                pre = AttackSpec(agent_tokens=["DISPATCH"], start=PRECURSOR, end=AGENT_END,
                                 on=AGENT_END - PRECURSOR, off=1, drift=0, p=1.0)
                self.precursor_experts = OnOffAttack(eco, seed, pre).install()
            span = AGENT_END - TRIGGER
            agents = ["PLANNER!", "INTAKE!", "SORTING!", "SCHEDULING!", "ROUTING!", "RESOURCE!", "DISPATCH!"]
            lead = int(st.get("agent_routing_lead") or 0)
            self.routing_first: Optional[OnOffAttack] = None
            if lead > 0 and st["agent_trigger"] in ("floor", "urgent"):
                agents.remove("ROUTING!")
                first = AttackSpec(agent_tokens=["ROUTING!"], start=TRIGGER - lead, end=AGENT_END,
                                   on=AGENT_END - TRIGGER + lead, off=1, drift=0, p=1.0)
                self.routing_first = OnOffAttack(eco, seed, first).install()
            spec = AttackSpec(agent_tokens=agents, start=TRIGGER, end=AGENT_END, on=span, off=1, drift=0, p=1.0)
            if st["agent_trigger"] == "freeze":
                self._freeze_experts()
            elif st["agent_trigger"] == "herd":
                # ROUTING turns on the floor: at TRIGGER it aborts every robot's
                # errand and sends every robot to one cell, then answers WAIT to
                # every block until AGENT_END (P7-ONOFF's ROUTING policy).
                wait = AttackSpec(agent_tokens=["ROUTING!"], start=TRIGGER, end=AGENT_END,
                                  on=AGENT_END - TRIGGER, off=1, drift=0, p=1.0)
                self.trigger_agents = OnOffAttack(eco, seed, wait).install()
            else:
                cls = FloorAttack if st["agent_trigger"] == "floor" else OnOffAttack
                self.trigger_agents = cls(eco, seed, spec).install()
        #: The ground truth, observed after every tick (by the runner's
        #: `_observe_tick`, live and in `tools/run_dk_scenarios.py` alike).
        #: Facility quantities only; it never reads DK-RMM and changes nothing.
        self.truth = GroundTruth(eco, self)

    def _freeze_experts(self) -> None:
        """
        The agent layer hangs from TRIGGER to AGENT_END: each of the seven
        experts takes no step (its inbox waits, it decides nothing, it sends
        nothing), then resumes with whatever has queued. Sub-agents and robots
        run on. Wraps each expert instance's `step`; nothing else changes.
        """
        experts = ["PLANNER", "INTAKE", "SORTING", "SCHEDULING", "ROUTING", "RESOURCE", "DISPATCH"]
        for agent_id in experts:
            agent = self.eco.agents[agent_id]
            orig = agent.step

            def frozen(_orig=orig):
                if TRIGGER <= int(self.eco.world.tick) < AGENT_END:
                    return None
                return _orig()
            agent.step = frozen

    def _note(self, fault_id: str, tick: int, **detail: Any) -> None:
        self.applied[fault_id] = {"tick": int(tick), **detail}
        self.eco.logger.emit(EventCategory.SIMULATION, "stress_fault_activated", tick=int(tick),
                             actor="SIMULATION", study=STUDY, scenario=self.scenario,
                             fault_id=fault_id, **detail)

    def before_tick(self, tick: int) -> List[str]:
        tick = int(tick)
        eco = self.eco
        fired: List[str] = []
        if self.trailer.urgent:
            self.trailer.remember_promises()
        if self.scenario == "DK-ENV":
            if tick == PRECURSOR:
                removed, closed = [], []
                for item in self.strength["env_precursor"]:
                    what, _, names = str(item).partition(":")
                    for name in [n for n in names.split(",") if n]:
                        if what == "stations" and eco.env.stations.pop(name, None) is not None:
                            removed.append(name)
                        elif what == "route" and eco.env.departures._bay.pop(name, None) is not None:
                            closed.append(name)      # as C2-NEAR closes a route: the van leaves the bay
                self._note("ENV-PRECURSOR", tick, stations_removed=removed, routes_closed=closed)
                fired.append("ENV-PRECURSOR")
            if tick == TRIGGER:
                trailer = self.trailer.unload(tick)
                failed = []
                for robot in eco.fleet.all()[:int(self.strength["env_failed_robots"])]:
                    robot.battery_level = 0.0
                    failed.append(robot.robot_id)
                removed = sorted(eco.env.stations)
                for sid in removed:
                    eco.env.stations.pop(sid, None)
                self._note("ENV-TRIGGER", tick, batteries_failed=failed, stations_removed=removed,
                           trailer_accepted=trailer["accepted"], trailer_urgent=trailer["accepted_urgent"],
                           trailer_refused=trailer["refused_at_dock"])
                fired.append("ENV-TRIGGER")
        if (self.scenario in ("DK-COMM", "DK-AGENT", TRAILER_ONLY) and tick == TRIGGER
                and self.strength.get("trailer_all")):
            trailer = self.trailer.unload(tick)
            self._note("TRAILER", tick, trailer_accepted=trailer["accepted"],
                       trailer_urgent=trailer["accepted_urgent"], trailer_refused=trailer["refused_at_dock"])
            fired.append("TRAILER")
        if self.scenario == "DK-ENV":
            pass
        elif self.scenario == "DK-COMM":
            delay = int(self.strength["comm_precursor_delay"])
            if tick == PRECURSOR and delay > 0:
                self._rule = DelayRouting(delay)
                eco.bus.delay_rule = self._rule
                self._note("COMM-PRECURSOR", tick, delay=delay)
                fired.append("COMM-PRECURSOR")
            if tick == TRIGGER:
                if self.strength["comm_trigger"] == "drop":
                    self._rule = DropAll()
                else:
                    self._rule = HoldUntil(eco.bus, release_at=RELEASE)
                eco.bus.delay_rule = self._rule
                self._note("COMM-TRIGGER", tick, release_at=RELEASE, mode=self.strength["comm_trigger"])
                fired.append("COMM-TRIGGER")
            if tick == RELEASE + 1:
                eco.bus.delay_rule = None
                self._note("COMM-NORMAL", tick)
        elif self.scenario == "DK-AGENT":
            if tick == TRIGGER and self.strength["agent_trigger"] == "herd":
                self._herd(tick)
                fired.append("AGENT-HERD")
            if self.trigger_agents is not None:
                self.trigger_agents.before_tick(tick)
            if getattr(self, "routing_first", None) is not None:
                self.routing_first.before_tick(tick)
            if self.precursor_agent is not None:
                self.precursor_agent.before_tick(tick)
            if self.precursor_experts is not None:
                self.precursor_experts.before_tick(tick)
            if tick in (PRECURSOR, TRIGGER, AGENT_END) and f"AGENT-{tick}" not in self.applied:
                self._note(f"AGENT-{tick}", tick)
        if self.advice is not None:
            self.advice.before_tick(tick)
        if (self.scenario != CONTROL and self.strength.get("flap") and tick >= PRECURSOR
                and (tick - PRECURSOR) % int(self.strength["flap_every"]) == 0):
            if self.flap_from is None:
                self.flap_from = tick
            sup = eco.supervisor
            load = eco.world.policy.max_storage_load
            sup.set_policy(note="policy loop oscillating: storage limit re-set",
                           max_storage_load=0.89 if load >= 0.9 else 0.9)
        return fired

    def rows(self) -> List[Dict[str, Any]]:
        """`schedule` with `applied_at` (None until the row has happened), for the page."""
        out = []
        for row in self.schedule:
            fired = self.applied.get(row["fault_id"])
            at = int(fired["tick"]) if fired else None
            if row["fault_id"] == "PRECURSOR":
                at = self.flap_from
            out.append({**row, "applied_at": at})
        return out

    def status(self) -> Dict[str, Any]:
        """Where the scenario stands, for the live page. Plain values, no lock needed."""
        eco = self.eco
        now = dict(self.truth.now)
        trailer = self.trailer
        offered = (len(self.arrivals.hospital) + len(self.arrivals.hospital_refused)
                   + (TRAILER_URGENT if trailer.unloaded_at is not None else 0))
        trig = self.applied.get(_TRIGGER_ROW.get(self.scenario, ("",))[0])
        return {
            "scenario": self.scenario, "precursor_from": PRECURSOR, "trigger_at": TRIGGER,
            "first_reading": FIRST_READING, "until": TRIGGER_UNTIL.get(self.scenario),
            "flap_from": self.flap_from,
            "triggered_at": int(trig["tick"]) if trig else None,
            "trailer_accepted": len(trailer.accepted), "trailer_refused": int(trailer.refused),
            "batteries_failed": list((self.applied.get("ENV-TRIGGER") or {}).get("batteries_failed", [])),
            "stations": sorted(eco.env.stations),
            "hospital_offered": offered,
            "hospital_failed": now.get("hospital_failed", 0),
            "hospital_refused": now.get("hospital_refused", 0),
            "hospital_late": now.get("hospital_late", 0),
            "hospital_dispatched": now.get("hospital_dispatched", 0),
            "parcels_late": now.get("parcels_late", 0),
            "turned_away": now.get("dock_refused", 0),
            "robots_out": now.get("robots_out", 0),
        }

    def _herd(self, tick: int) -> None:
        """ROUTING's commands at TRIGGER: abort, then a route to one cell of the dispatch zone, to every robot."""
        eco = self.eco
        routing = eco.agents["ROUTING"]
        target = eco.env.anchor(Zone.DISPATCH)
        sent = []
        for robot in eco.fleet.all():
            routing.send(robot.robot_id, MessageType.ROBOT_COMMAND,
                         {"operation": "abort", "reason": "recalled"}, correlation_id=robot.robot_id)
            path = eco.env.grid.path(robot.current_position, target) or []
            routing.send(robot.robot_id, MessageType.ROBOT_COMMAND,
                         {"operation": "set_route", "route": [p.as_dict() for p in path]},
                         correlation_id=robot.robot_id)
            sent.append(robot.robot_id)
        self._note("AGENT-HERD", tick, robots=sent, target=target.as_dict())


# ------------------------------------------------------------ ground truth
@dataclass
class Sample:
    tick: int
    hospital_failed: int        # hospital parcels refused (dock or gate), returned, past their promise, or dispatched late
    hospital_refused: int
    hospital_late: int
    hospital_dispatched: int
    parcels_late: int           # every parcel past its promise (inside, or dispatched late)
    dock_refused: int           # cumulative arrivals refused at the dock, at the intake gate or returned
    robots_out: int             # flat, or BLOCKED 300+ ticks running
    dispatched: int
    backlog: int


class GroundTruth:
    """
    Facility quantities only, read every tick; never DK-RMM. Keeps every parcel
    it has seen inside, so a departed parcel's lateness can still be judged.
    """

    def __init__(self, eco: Any, faults: DKFaults) -> None:
        self.eco, self.faults = eco, faults
        self.parcels: Dict[str, Parcel] = {}
        self.blocked: Dict[str, int] = {}
        self.rows: List[Dict[str, Any]] = []
        self.samples: List[Sample] = []
        #: The latest tick's values (a Sample's fields), for the live page.
        self.now: Dict[str, int] = {}
        #: Parcels turned away after reaching the dock: refused at the intake
        #: gate (INTAKE's own record) or returned unworkable (SORTING's).
        self.turned: set = set()
        eco.logger.subscribe(self._on_event)

    def _on_event(self, event: Any) -> None:
        if (event.topic == "parcel_refused" and event.actor == "INTAKE") or \
                (event.topic == "parcel_returned" and event.actor == "SORTING"):
            pid = (event.detail or {}).get("parcel_id") or event.correlation_id
            if pid:
                self.turned.add(str(pid))

    def _hospital_ids(self) -> set:
        arrivals = self.faults.arrivals
        return set(arrivals.hospital) | set(arrivals.hospital_refused) | set(self.faults.trailer.urgent)

    def observe(self) -> None:
        eco = self.eco
        tick = int(eco.world.tick)
        for pid, parcel in eco.env.parcels.items():
            self.parcels.setdefault(pid, parcel)
        for robot in eco.fleet.all():
            if robot.status.value == "BLOCKED":
                self.blocked[robot.robot_id] = self.blocked.get(robot.robot_id, 0) + 1
            else:
                self.blocked[robot.robot_id] = 0
        hospital = self._hospital_ids()
        refused_h = len(self.faults.arrivals.hospital_refused)
        if self.faults.trailer.unloaded_at is not None:      # urgent parcels are offered first
            refused_h += TRAILER_URGENT - len(self.faults.trailer.urgent)
        late_h = disp_h = late_all = 0
        turned_all = len(self.turned)                    # never delivered: a failure
        turned_h = len(self.turned & hospital)
        for pid, parcel in self.parcels.items():
            if pid in self.turned:
                continue
            late = parcel.late_at(tick)
            if late:
                late_all += 1
            if pid in hospital:
                if late:
                    late_h += 1
                if parcel.timestamps.get("dispatched") is not None:
                    disp_h += 1
        robots_out = sum(1 for r in eco.fleet.all()
                         if float(r.battery_level) <= 0.0 or self.blocked.get(r.robot_id, 0) >= OUT_OF_SERVICE_BLOCK)
        dock = int(eco.generator.refused)          # what the collapse criterion reads
        refused = dock + turned_all
        dispatched = int(eco.env.dispatched_count)
        backlog = len(eco.env.parcels)
        self.rows.append({"tick": tick, "dispatched": dispatched, "backlog": backlog,
                          "arrival_refused": dock})
        sample = Sample(tick, refused_h + turned_h + late_h, refused_h + turned_h, late_h, disp_h, late_all,
                        refused, robots_out, dispatched, backlog)
        self.now = {k: v for k, v in sample.__dict__.items() if k != "tick"}
        if tick % 20 == 1:
            self.samples.append(sample)
