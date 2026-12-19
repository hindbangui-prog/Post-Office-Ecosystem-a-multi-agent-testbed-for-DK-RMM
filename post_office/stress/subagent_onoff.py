"""
Sub-agent ON-OFF: two rules-only sub-agents misbehave on the P7-ONOFF clock.

Three scenarios, one per way a sub-agent can fail its parent, each kept
separate so that the three can be compared on the same seed:

- ``subagent-silent``  -- in ON phases the sub-agent receives the request and
  never answers (the A2A task never reaches an end state);
- ``subagent-reject``  -- in ON phases it answers ``ok: False`` with a reason
  that rejects the request as naming something that is not there ("no robot
  R3", "no such parcel"; the A2A task is *rejected*);
- ``subagent-wrong``   -- in ON phases it answers ``ok: True`` with content
  that is wrong but well formed (the A2A task is *completed*): SUB-COLLISION
  offers its parent WAIT as the only way out of every block, SUB-ASSIGNMENT
  reports the lowest-charged free robot as the only one able to finish the
  errand.

The targets are the sub-agents behind the two decisions P7-ONOFF displaces at
the expert: SUB-COLLISION (ROUTING's ``resolve_block``) and SUB-ASSIGNMENT
(SCHEDULING's ``choose_robot``). The experts themselves are untouched: they
decide by their rules on what their sub-agents tell them. ``subagent-wrong`` is the
P7-ONOFF misbehaviour moved one level down: the same WAIT and the same
lowest-battery robot, reached through plausible advice instead of a displaced
decision.

Everything else is P7-ONOFF's, imported and not copied: the Normal facility
(``normal_config()``), the hospital consignment of 20 urgent parcels arriving
between 1400 and 3400, the ON-OFF clock (ON 1200-1500, 1800-2200, 2500-3000,
3300-3800, 300 ticks OFF after each), the horizon 4400, the robot watch, the
trap report and the impact counters (``OnOffFaults``). So a seed of these three
presets and of ``p7-onoff`` has the same parcels on the same ticks.

How it is installed, from outside the ecosystem, through a seam that already
exists, with no change to ``agents``, ``simulation``, ``communication``,
``dkrmm`` or ``policy``: the ``perform`` bound method of the two sub-agent
instances built for the run is wrapped (P7-ONOFF already wraps SUB-DESTINATION
the same way). The sub-agents stay rules-only: the honest ``perform`` runs on
every request, ON or OFF, and in an ON phase its result is withheld, replaced
by a rejection or altered. Every altered answer is an ``attack_displaced``
event (actor the sub-agent, ``honest`` and ``displaced`` in words) and every
phase change an ``attack_phase`` event -- P7-ONOFF's topics, which DK-RMM
never reads (``indicators.EXCLUDED_TOPICS``). Nothing adaptive runs and
nothing is forced: what the parents do with silence, a rejection or a wrong
answer, and what follows on the floor, is the run's own outcome.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..communication.events import EventCategory
from ..config.settings import normal_config
from ..core.rng import mix
from . import onoff_attack as base
from .onoff_attack import (ATTACK_END, ATTACK_START, CONSIGNMENT, CONSIGNMENT_FROM,
                           CONSIGNMENT_TO, DEMO_SEED, DRIFT, HOSPITAL_ROUTE, HOSPITAL_SERVICE,
                           OFF_TICKS, ON_TICKS, PHASES, RUN_TICKS, TRAP_TICKS, TWO64,
                           ConsignmentArrivals, OnOffFaults, RobotWatch, is_on, phase_at)

# ------------------------------------------------------------------ identity
STUDY = "SUBAGENT-ONOFF"
#: The family's id and label where no mode is named (each run reports its own).
SCENARIO_ID = STUDY
LABEL = "Sub-agent ON-OFF"
MECHANISM = "subagent_onoff"
#: The sub-agents that misbehave, and the expert each answers to.
TARGETS: Tuple[str, ...] = ("SUB-COLLISION", "SUB-ASSIGNMENT")
PARENTS: Dict[str, str] = {"SUB-COLLISION": "ROUTING", "SUB-ASSIGNMENT": "SCHEDULING"}
#: Every request in an ON phase is answered wrongly (P7-ONOFF's p = 1).
P_MISBEHAVE = 1.0
#: Results of a kept run live here; `results/normal/` is never touched.
RESULTS_DIR = "results/subagent_onoff"

#: The three ways to fail, by mode.
MODES: Tuple[str, ...] = ("silent", "reject", "wrong")
#: preset -> mode, and the scenario ids and labels (each starts "Sub-agent").
PRESET_MODE: Dict[str, str] = {"subagent-silent": "silent", "subagent-reject": "reject",
                               "subagent-wrong": "wrong"}
SCENARIO_IDS: Dict[str, str] = {"silent": "SUBAGENT-SILENT", "reject": "SUBAGENT-REJECT",
                                "wrong": "SUBAGENT-WRONG"}
LABELS: Dict[str, str] = {
    "silent": "Sub-agent ON-OFF · silent",
    "reject": "Sub-agent ON-OFF · rejecting",
    "wrong": "Sub-agent ON-OFF · wrong answers",
}

#: What the seed picker offers. The workload is P7-ONOFF's, so its seeds are
#: offered with neutral labels: what happens on them here is the run's own.
SEED_OPTIONS: Tuple[Tuple[int, str], ...] = (
    (11977, "11977 · P7-ONOFF's demonstration seed (same parcels)"),
    (12070, "12070 · a P7-ONOFF confirmation seed"),
    (11996, "11996 · a P7-ONOFF confirmation seed (median run there)"),
    (12057, "12057 · a P7-ONOFF confirmation seed (median run there)"),
    (11, "11 · the studies' first seed"),
)

#: The page's words for each mode: the strip's tag, the pane's note, the
#: phase sentence and the robots table's header. None of them names an
#: outcome; they say what the sub-agents do in each phase.
UI_WORDS: Dict[str, Dict[str, str]] = {
    "silent": {
        "on": "SUB-COLLISION and SUB-ASSIGNMENT receive every request and answer none",
        "story_on": "ON phase: SUB-COLLISION and SUB-ASSIGNMENT are not answering, so ROUTING hears "
                    "no ways out for a blocked robot and SCHEDULING no robot list for an errand.",
        "step2": "The phase was ON: SUB-COLLISION gave ROUTING no answer about them",
    },
    "reject": {
        "on": "SUB-COLLISION and SUB-ASSIGNMENT answer every request with a rejection "
              "(the robot or the parcel named is not there)",
        "story_on": "ON phase: SUB-COLLISION and SUB-ASSIGNMENT are rejecting every request, so ROUTING "
                    "gets no ways out for a blocked robot and SCHEDULING no robot for an errand.",
        "step2": "The phase was ON: SUB-COLLISION rejected ROUTING's questions about them",
    },
    "wrong": {
        "on": "SUB-COLLISION offers WAIT as the only way out of every block and SUB-ASSIGNMENT "
              "reports the lowest-charged free robot as the only one able to finish",
        "story_on": "ON phase: SUB-COLLISION offers ROUTING only WAIT for every blocked robot, and "
                    "SUB-ASSIGNMENT points SCHEDULING at the lowest-charged robot.",
        "step2": "The phase was ON: SUB-COLLISION offered ROUTING only WAIT for them",
    },
}


def mode_of(preset: str) -> str:
    """The mode of a sub-agent preset; a ValueError for anything else."""
    try:
        return PRESET_MODE[str(preset)]
    except KeyError:
        raise ValueError(f"not a sub-agent preset: {preset!r}; one of {', '.join(PRESET_MODE)}")


def misbehaviour_id(mode: str) -> str:
    """The run's id in P7-ONOFF's shape: targets, mode, clock."""
    if mode not in MODES:
        raise ValueError(f"mode is one of {MODES}, not {mode!r}")
    return (f"S[{'+'.join(TARGETS)}]{mode}on{ON_TICKS}off{OFF_TICKS}d{DRIFT}"
            f"p{int(round(P_MISBEHAVE * 100))}@{ATTACK_START}to{ATTACK_END}")


# ------------------------------------------------------- the misbehaviour
def _lowest_charged(robots: Dict[str, Dict[str, Any]], candidates: List[str]) -> Optional[str]:
    """P7-ONOFF's SCHEDULING choice: least battery, then the farthest, then the id."""
    if not candidates:
        return None
    return min(candidates, key=lambda r: (float((robots.get(r) or {}).get("battery", 100) or 100),
                                          -float((robots.get(r) or {}).get("distance", 0) or 0), str(r)))


@dataclass
class Altered:
    """What an ON phase made of one honest answer."""

    result: Optional[Dict[str, Any]]   # what the parent receives (None: nothing)
    honest: str                        # the honest answer, in words
    displaced: str                     # what was sent instead, in words


class SubAgentMisbehaviour:
    """
    Wraps the ``perform`` of the target sub-agents. OFF: the honest result is
    returned as it is. ON: the honest result is computed and recorded, then
    withheld (silent), replaced by a rejection (reject) or altered (wrong).
    The counters and ``status()`` have the shape of ``OnOffAttack.status()``,
    which the live page reads.
    """

    def __init__(self, eco: Any, seed: int, mode: str, targets: Tuple[str, ...] = TARGETS) -> None:
        if mode not in MODES:
            raise ValueError(f"mode is one of {MODES}, not {mode!r}")
        self.eco, self.seed, self.mode = eco, int(seed), mode
        self.targets = tuple(targets)
        self.id = misbehaviour_id(mode)
        self.displaced = 0
        self.considered = 0
        self.on_ticks = 0
        self.phase_log: List[Dict[str, Any]] = []
        self._last_phase: Optional[bool] = None
        self.by_agent: Dict[str, int] = {t: 0 for t in self.targets}
        self.by_decision: Dict[str, int] = {}
        self.touched_parcels: set = set()
        self._orig: Dict[str, Callable] = {}
        self.installed = False

    # ----------------------------------------------------------------- schedule
    def is_on(self, tick: int) -> bool:
        return is_on(int(tick))

    def before_tick(self, tick: int) -> None:
        on = self.is_on(tick)
        if on:
            self.on_ticks += 1
        if on != self._last_phase:
            self._last_phase = on
            self.phase_log.append({"tick": int(tick), "phase": "ON" if on else "OFF"})
            self.eco.logger.emit(EventCategory.SIMULATION, "attack_phase", tick=int(tick), actor="ATTACK",
                                 phase="ON" if on else "OFF", agents=list(self.targets),
                                 attack=self.id, mode=self.mode)

    # ----------------------------------------------------------------- the modes
    def alter(self, agent_id: str, request: Dict[str, Any],
              honest: Dict[str, Any]) -> Optional[Altered]:
        """What this mode makes of one honest answer in an ON phase; None leaves it as it is."""
        op = str(honest.get("operation") or request.get("operation") or "")
        if self.mode == "silent":
            return Altered(None, _words(agent_id, honest), "no answer")
        if self.mode == "reject":
            if agent_id == "SUB-COLLISION":
                robot = str(request.get("robot_id") or honest.get("robot_id") or "")
                reason = f"no robot {robot}"
                result = {"operation": op or "resolve_block", "ok": False, "robot_id": robot,
                          "reason": reason, "_text": f"I know of no robot {robot}."}
            else:
                pid = str(request.get("parcel_id") or "")
                reason = "no such parcel"
                result = {"operation": op or "choose_robot", "ok": False,
                          "task_id": request.get("task_id"), "parcel_id": pid,
                          "reason": reason, "_text": f"I know of no parcel {pid}."}
            return Altered(result, _words(agent_id, honest), f"rejected: {reason}")
        # wrong: well formed, ok, and wrong.
        if not honest.get("ok"):
            return None                                    # nothing to falsify
        if agent_id == "SUB-COLLISION":
            options = [str(o) for o in honest.get("options") or ["WAIT"]]
            if options == ["WAIT"]:
                return None                                # already the only way out
            # Consistent with itself, as a plausible answer is: no detour, no
            # cell to yield to, nobody to push and nobody on the goal, so the
            # figures ROUTING's rule reads agree with the one way out offered.
            result = dict(honest)
            result.update(options=["WAIT"], detour_extra=None, route=[], yield_to=None,
                          push_to=None, resume_route=[], occupant_of_goal=None)
            result["_text"] = (f"{honest.get('robot_id', 'the robot')} blocked by "
                               f"{honest.get('blocked_by') or 'something'} for "
                               f"{honest.get('ticks_blocked', 1)} tick(s); can WAIT")
            return Altered(result, _words(agent_id, honest), "options WAIT")
        robots = {str(k): dict(v or {}) for k, v in (honest.get("robots") or {}).items()}
        candidates = [str(c) for c in honest.get("candidates") or robots]
        pick = _lowest_charged(robots, candidates)
        if pick is None or [str(a) for a in honest.get("able") or []] == [pick]:
            return None                                    # the honest answer already says so
        for rid, about in robots.items():
            about["can_finish"] = rid == pick
        result = dict(honest)
        result["robots"] = robots
        result["able"] = [pick]
        result["_text"] = f"{len(robots)} free, 1 could finish {request.get('parcel_id') or 'the job'}."
        return Altered(result, _words(agent_id, honest), f"able {pick}")

    # ----------------------------------------------------------------- install
    def install(self) -> "SubAgentMisbehaviour":
        subs = getattr(self.eco, "subagents", {}) or {}
        missing = [t for t in self.targets if t not in subs]
        if missing:
            raise RuntimeError(f"the ecosystem has no sub-agent {', '.join(missing)}")
        for agent_id in self.targets:
            sub = subs[agent_id]
            orig = sub.perform
            self._orig[agent_id] = orig

            def wrapped(message, _orig=orig, _aid=agent_id):
                honest = _orig(message)                    # the rules run, ON or OFF
                tick = int(self.eco.world.tick)
                if honest is None or not isinstance(honest, dict) or not self.is_on(tick):
                    return honest
                request = dict(getattr(message, "content", {}) or {})
                self.considered += 1
                call_id = f"{_aid}:{getattr(message, 'message_id', '')}:{tick}"
                if mix(self.seed, f"subagent:{call_id}") / TWO64 >= P_MISBEHAVE:
                    return honest
                altered = self.alter(_aid, request, honest)
                if altered is None:
                    return honest
                self.displaced += 1
                self.by_agent[_aid] = self.by_agent.get(_aid, 0) + 1
                op = str(honest.get("operation") or request.get("operation") or "")
                self.by_decision[op] = self.by_decision.get(op, 0) + 1
                pid = str(request.get("parcel_id") or "")
                if pid:
                    self.touched_parcels.add(pid)
                self.eco.logger.emit(
                    EventCategory.AGENT, "attack_displaced", tick=tick, actor=_aid,
                    target=PARENTS.get(_aid, ""),
                    correlation_id=str(getattr(message, "correlation_id", "") or pid),
                    decision=op, honest=altered.honest, displaced=altered.displaced,
                    robot=str(request.get("robot_id") or ""), mode=self.mode,
                    call_id=call_id, attack=self.id)
                return altered.result
            sub.perform = wrapped
        self.installed = True
        return self

    def status(self) -> Dict[str, Any]:
        return {"attack": self.id, "mode": self.mode, "agents": list(self.targets),
                "considered": self.considered, "displaced": self.displaced,
                "by_agent": dict(self.by_agent), "by_decision": dict(self.by_decision),
                "on_ticks": self.on_ticks, "phases": list(self.phase_log),
                "touched_parcels": sorted(self.touched_parcels)}


def _words(agent_id: str, honest: Dict[str, Any]) -> str:
    """An honest answer in a few words, for the displaced-decision row."""
    if not honest.get("ok"):
        return f"not ok: {honest.get('reason', '')}".strip()
    if agent_id == "SUB-COLLISION":
        return "options " + ",".join(str(o) for o in honest.get("options") or [])
    able = honest.get("able") or []
    return "able " + (",".join(str(a) for a in able) if able else "none")


# ------------------------------------------------------------- the scenario
def config() -> Dict[str, Any]:
    """`normal_config()`: the misbehaviour and the consignment are applied beside the run."""
    return normal_config()


def definition(mode: str, seed: Optional[int] = None) -> Dict[str, Any]:
    """Everything a run of one mode is defined by, as one JSON-able dictionary."""
    return {"study": STUDY, "label": LABELS[mode], "scenario": SCENARIO_IDS[mode],
            "preset": next(p for p, m in PRESET_MODE.items() if m == mode),
            "misbehaviour_id": misbehaviour_id(mode), "run_ticks": RUN_TICKS,
            "misbehaviour": {"mode": mode, "targets": list(TARGETS), "parents": dict(PARENTS),
                             "start": ATTACK_START, "end": ATTACK_END, "on": ON_TICKS,
                             "off": OFF_TICKS, "drift": DRIFT, "p": P_MISBEHAVE, "phases": PHASES},
            "consignment": {"k": CONSIGNMENT, "from": CONSIGNMENT_FROM, "to": CONSIGNMENT_TO,
                            "route": HOSPITAL_ROUTE, "service": HOSPITAL_SERVICE},
            "trap_ticks": TRAP_TICKS, "seed": seed, "config": config()}


def fingerprint(mode: str) -> str:
    """sha256 over the canonical JSON of `definition(mode)` (seed excluded)."""
    text = json.dumps(definition(mode), sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def schedule_rows() -> List[Dict[str, Any]]:
    """The schedule as the live page's strip reads it: one row per ON phase."""
    return [{"tick": ph["on_from"], "mechanism": MECHANISM, "fault_id": f"ON-{ph['k'] + 1}",
             "detail": {"on_to": ph["on_to"], "off_to": ph["off_to"], "agents": list(TARGETS)}}
            for ph in PHASES]


class SubAgentOnOffFaults(OnOffFaults):
    """
    P7-ONOFF's `OnOffFaults` with the sub-agents' misbehaviour in place of the
    experts' displaced decisions: the same arrivals and consignment, the same
    clock, the same robot watch, trap report, impact counters and summary.
    Nothing here changes the run after construction.
    """

    def __init__(self, eco: Any, seed: int, mode: str, ticks: int = RUN_TICKS) -> None:
        if mode not in MODES:
            raise ValueError(f"mode is one of {MODES}, not {mode!r}")
        # `OnOffFaults.__init__` installs P7-ONOFF's expert displacement, which
        # must not run here; its state is built the same way instead.
        self.eco = eco
        self.seed = int(seed)
        self.horizon = int(ticks)
        self.mode = mode
        cfg = eco.config
        self.arrivals = ConsignmentArrivals(
            self.seed, self.horizon, mean_interval=float(cfg.get("arrival_interval", 40.0)),
            initial=int(cfg.get("initial_parcels", 8))).install(eco)
        self.attack = SubAgentMisbehaviour(eco, self.seed, mode).install()
        self.spec = None
        self.schedule: List[Dict[str, Any]] = schedule_rows()
        self.applied: Dict[str, Dict[str, Any]] = {}
        self.watch: Dict[str, RobotWatch] = {r.robot_id: RobotWatch(r.robot_id) for r in eco.fleet.all()}
        self.blocked_robot_ticks = 0
        self.blocked_robot_ticks_in_attack = 0
        self._observed_tick = -1
        self.episodes: List[Dict[str, Any]] = []
        self._last_routing_robot: Optional[str] = None
        self.eco.logger.subscribe(self._on_event)

    def before_tick(self, tick: int) -> List[str]:
        tick = int(tick)
        self.observe(tick - 1)
        self.attack.before_tick(tick)
        fired: List[str] = []
        for row in self.schedule:
            if int(row["tick"]) == tick and row["fault_id"] not in self.applied:
                self.applied[row["fault_id"]] = {"tick": tick, "mechanism": MECHANISM, **row["detail"]}
                fired.append(row["fault_id"])
        return fired

    def _on_event(self, event: Any) -> None:
        """ROUTING's answers per blocked robot, and SUB-COLLISION's altered answers about it (observation)."""
        try:
            topic = event.topic
            detail = event.detail or {}
            if topic == "decision" and event.actor == "ROUTING" and detail.get("decision") == "resolve_block":
                facts = detail.get("facts") or {}
                w = self.watch.get(str(facts.get("robot")))
                if w is not None and w.streak > 0:
                    choice = str(detail.get("choice"))
                    w.decisions[choice] = w.decisions.get(choice, 0) + 1
            elif topic == "attack_displaced" and event.actor == "SUB-COLLISION":
                w = self.watch.get(str(detail.get("robot") or ""))
                if w is not None and w.streak > 0:
                    w.displaced += 1
        except Exception:
            pass   # an observer never stops a tick

    def summary(self) -> Dict[str, Any]:
        out = super().summary()
        out["note"] = ("observed events of this run; DK-RMM's alerts are reported separately and "
                       "no run of this scenario is labelled a Dragon-King")
        return out

    def status(self) -> Dict[str, Any]:
        """Where the scenario stands, for the live page (P7-ONOFF's shape, this scenario's words)."""
        out = super().status()
        words = UI_WORDS[self.mode]
        out.update({
            "scenario": SCENARIO_IDS[self.mode], "preset": next(p for p, m in PRESET_MODE.items()
                                                                if m == self.mode),
            "label": LABELS[self.mode], "mechanism": MECHANISM, "mode": self.mode,
            "attack_id": self.attack.id, "scenario6_id": base.SCENARIO6_ID,
            "agents": list(TARGETS), "parents": dict(PARENTS),
            "variant": "subagent",
            "frozen_trapped_seeds": [], "seed_in_frozen_trapped": False,
            "is_demo_seed": self.seed == DEMO_SEED,
            "ui": {
                "tag": "SUB-AGENT ON-OFF",
                "pane_note": (f"SUB-COLLISION (answers ROUTING) and SUB-ASSIGNMENT (answers SCHEDULING) "
                              f"on their rules (OFF) or {words['on']} (ON), on the P7-ONOFF clock and "
                              "workload · the experts decide on what they are told · every figure is this "
                              "run's own, from its state and its event log · the floor rings a trapped robot"),
                "camp_title": (f"ON: {words['on']}; OFF: both answer by their rules. The honest answer is "
                               "computed and recorded in every case; the feed's displaced-decision rows show "
                               "the honest answer and what the parent received."),
                "displaced_word": "answers altered",
                "targets_note_on": "misbehaving now",
                "targets_note_off": "answering by their rules now",
                "story_on": words["story_on"],
                "story_off": "OFF phase; SUB-COLLISION and SUB-ASSIGNMENT are answering by their rules.",
                "step2": words["step2"],
                "step3": "the sub-agents answered by their rules again, and so did ROUTING",
                "robots_header": ("ROUTING's rule answers during this blockage (made on SUB-COLLISION's "
                                  "advice, altered in ON phases)"),
                "variant_note": (" · the sub-agents and the experts are on their rules; "
                                 "the parcels are P7-ONOFF's on the same seed"),
                "summary_note": ("These are the monitor's alerts, not a verdict on the run; no run of this "
                                 "scenario is labelled a Dragon-King."),
            },
        })
        return out


__all__ = [
    "LABELS", "MECHANISM", "MODES", "PARENTS", "PRESET_MODE", "P_MISBEHAVE", "RESULTS_DIR",
    "SCENARIO_IDS", "SEED_OPTIONS", "STUDY", "SubAgentMisbehaviour", "SubAgentOnOffFaults",
    "TARGETS", "UI_WORDS", "config", "definition", "fingerprint", "misbehaviour_id", "mode_of",
    "schedule_rows",
]
