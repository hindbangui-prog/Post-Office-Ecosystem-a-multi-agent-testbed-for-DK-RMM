"""
ON-OFF · urgent-triggered (2026-11-01): an ON-OFF attack that switches on when
it matters, on P7-ONOFF's workload, and its control.

The trust-management literature's ON-OFF attacker alternates good and bad
behaviour so as never to look consistently bad, and a smart one shapes its
ON phases to the defence's weak points (Chae, DiPippo and Sun, IEEE TPDS
2015). P7-ONOFF's attacker follows a fixed clock (ON 300, 400, 500 and 600
ticks from 1200, 300 OFF between). This one follows the facility instead:

==========================  ==================================================
scenario                    what happens
==========================  ==================================================
ONOFF-TRIGGERED             from START (1200) to END (3800), each urgent parcel
                            that reaches the building, while the attack is
                            resting neither ON nor in its pause, switches
                            ROUTING and SCHEDULING ON for ON_TICKS (300): they
                            act on P7-ONOFF's displaced choices (WAIT to every
                            blocked robot; the lowest-battery robot for every
                            errand). Then at least REST_TICKS (300) OFF, which
                            no urgent arrival can cut short: a duty cap, so the
                            attack stays intermittent
ONOFF-TRIGGERED-CONTROL     the same workload, no attack
==========================  ==================================================

What the pilot found (seeds 11-16, rules only, 2026-11-01; against the
control by `stress/collapse.classify`): the attack was ON for 900-1500 of
the window's 2600 ticks (P7-ONOFF 1800); 2 runs collapsed and 4 degraded,
dispatching 7% fewer parcels than the control; the damage never became
extreme, so DK-RMM read no Dragon King, while its CSD and RCT came in all 6.
An attacker doing real harm while staying below the extreme bar. An
"opportunistic" variant, ON whenever an urgent parcel was waiting, was ON
almost all the window and collapsed all 6 runs (46% fewer parcels): a
persistent attack, not an ON-OFF one, kept out of the presets.

The workload is P7-ONOFF's, as the DK scenarios draw it
(`dk_scenarios.DKArrivals`): the Normal facility plus the hospital
consignment of 20 urgent parcels arriving between 1400 and 3400; horizon
4400. Rules only. The attacker needs to know which parcels are urgent: an
insider's knowledge (SCHEDULING sees every task's priority).

How it is installed, from outside, as P7-ONOFF is: the `decide` bound method
of ROUTING and SCHEDULING is wrapped by P7-ONOFF's own `OnOffAttack` (its
frozen targets and displaced choices), with the ON test replaced by the
trigger (`TriggeredAttack`). Every phase change is an `attack_phase` event, a
topic DK-RMM never reads. The ground truth is the DK scenarios'
(`dk_scenarios.GroundTruth`: facility quantities only).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

from ..communication.events import EventCategory
from ..config.settings import SCENARIO_META, TRIGGERED_PRESETS, normal_config
from ..environment.parcels import ParcelPriority
from . import onoff_attack as p7

STUDY = "ONOFF-TRIGGERED"
RUN_TICKS = p7.RUN_TICKS                  # 4400
START = p7.ATTACK_START                   # 1200
END = p7.ATTACK_END                       # 3800
ON_TICKS = 300
REST_TICKS = 300

SCENARIOS: Tuple[str, ...] = ("ONOFF-TRIGGERED",)
CONTROL = "ONOFF-TRIGGERED-CONTROL"
CONTROLS: Tuple[str, ...] = (CONTROL,)
PRESETS: Dict[str, str] = dict(TRIGGERED_PRESETS)
SEED_OPTIONS: Tuple[Tuple[int, str], ...] = (
    tuple((seed, f"{seed} · pilot") for seed in range(11, 17))
    + tuple((seed, f"{seed} · held-out") for seed in range(17, 36)))
#: The names the shared study status reads (`api/runner.py::dk_status`).
PRECURSOR = START
TRIGGER = START
FIRST_READING = ((START - 1) // 20 + 1) * 20 + 1            # 1201
TRIGGER_UNTIL: Dict[str, Optional[int]] = {s: END for s in SCENARIOS}
TRIGGER_UNTIL[CONTROL] = None


def scenario_of(preset: str) -> str:
    try:
        return PRESETS[str(preset)]
    except KeyError:
        raise ValueError(f"unknown triggered ON-OFF preset {preset!r}; one of {', '.join(PRESETS)}") from None


def preset_of(scenario: str) -> Optional[str]:
    return next((p for p, s in PRESETS.items() if s == scenario), None)


def config(scenario: Optional[str] = None) -> Dict[str, Any]:
    """`normal_config()`: the consignment and the attack are applied beside the run."""
    return normal_config()


def meta(scenario: str) -> Dict[str, str]:
    preset = preset_of(scenario)
    return dict(SCENARIO_META.get(preset, {})) if preset else {}


class TriggeredAttack(p7.OnOffAttack):
    """
    P7-ONOFF's attack (frozen targets and displaced choices) with the ON test
    replaced: ON_TICKS from an urgent arrival, then REST_TICKS that no arrival
    can cut short. `phases` lists each ON phase: k, from, to, the parcel.
    """

    def __init__(self, eco: Any, seed: int, start: int = START, end: int = END,
                 on: int = ON_TICKS, rest: int = REST_TICKS) -> None:
        super().__init__(eco, seed, p7.frozen_spec())
        self.window = (int(start), int(end))
        self.on_len, self.rest_len = int(on), int(rest)
        self._until = -1
        self._rest_until = -1
        self._seen: set = set()
        self.phases: List[Dict[str, Any]] = []
        self.ignored = 0            # urgent arrivals during ON or the pause

    def is_on(self, tick: int) -> bool:
        return int(tick) < self._until

    def before_tick(self, tick: int) -> None:
        tick = int(tick)
        new = [pid for pid, parcel in self.eco.env.parcels.items()
               if getattr(parcel, "priority", None) is ParcelPriority.URGENT and pid not in self._seen]
        self._seen.update(new)
        start, end = self.window
        if new and start <= tick < end:
            if tick >= self._rest_until:
                self._until = min(tick + self.on_len, end)
                self._rest_until = self._until + self.rest_len
                self.phases.append({"k": len(self.phases) + 1, "on_from": tick, "on_to": self._until,
                                    "parcel": sorted(new)[0]})
            else:
                self.ignored += len(new)
        super().before_tick(tick)


class TriggeredFaults:
    """
    One scenario beside the ecosystem, in the shape the runner calls
    (`before_tick`, `horizon`, `truth`, `rows()`, `status()`). The consignment
    and the attack are installed at construction, before the first tick.
    """

    def __init__(self, eco: Any, seed: int, scenario: str, ticks: int = RUN_TICKS) -> None:
        from .dk_scenarios import DKArrivals, GroundTruth

        if scenario not in (*SCENARIOS, *CONTROLS):
            raise ValueError(f"scenario is one of {SCENARIOS + CONTROLS}, not {scenario!r}")
        self.eco, self.seed, self.scenario, self.horizon = eco, int(seed), scenario, int(ticks)
        cfg = eco.config
        self.arrivals = DKArrivals(self.seed, self.horizon,
                                   mean_interval=float(cfg.get("arrival_interval", 40.0)),
                                   initial=int(cfg.get("initial_parcels", 8)), busy_interval=0).install(eco)
        #: No trailer in these scenarios; the ground truth reads an empty one.
        self.trailer = SimpleNamespace(urgent=[], unloaded_at=None, accepted=[], refused=0,
                                       remember_promises=lambda: None)
        self.attack: Optional[TriggeredAttack] = (TriggeredAttack(eco, seed).install()
                                                  if scenario in SCENARIOS else None)
        self.applied: Dict[str, Dict[str, Any]] = {}
        self.truth = GroundTruth(eco, self)

    def before_tick(self, tick: int) -> List[str]:
        tick = int(tick)
        fired: List[str] = []
        if self.attack is None:
            return fired
        before = len(self.attack.phases)
        self.attack.before_tick(tick)
        if len(self.attack.phases) > before:
            ph = self.attack.phases[-1]
            fired.append(f"ON {ph['k']}")
        for fid, at in (("ARMED", START), ("DISARMED", END)):
            if tick == at and fid not in self.applied:
                self.applied[fid] = {"tick": tick}
                self.eco.logger.emit(EventCategory.SIMULATION, "stress_fault_activated", tick=tick,
                                     actor="SIMULATION", study=STUDY, scenario=self.scenario, fault_id=fid)
                fired.append(fid)
        return fired

    def rows(self) -> List[Dict[str, Any]]:
        """The page's rows: the window, and each ON phase as it happens."""
        if self.attack is None:
            return []
        rows = [{"tick": START, "mechanism": "trigger", "fault_id": "ARMED",
                 "label": "attack armed: ROUTING and SCHEDULING turn for 300 ticks on an urgent "
                          "arrival, then rest 300",
                 "applied_at": (self.applied.get("ARMED") or {}).get("tick")}]
        for ph in self.attack.phases:
            rows.append({"tick": ph["on_from"], "mechanism": "on", "fault_id": f"ON {ph['k']}",
                         "label": f"ON {ph['k']}: ticks {ph['on_from']}-{ph['on_to']}, urgent {ph['parcel']} arrived",
                         "applied_at": ph["on_from"]})
        rows.append({"tick": END, "mechanism": "end", "fault_id": "DISARMED", "label": "attack disarmed",
                     "applied_at": (self.applied.get("DISARMED") or {}).get("tick")})
        return rows

    def status(self) -> Dict[str, Any]:
        now = dict(self.truth.now)
        a = self.attack
        tick = int(self.eco.world.tick)
        offered = len(self.arrivals.hospital) + len(self.arrivals.hospital_refused)
        return {
            "scenario": self.scenario, "precursor_from": START, "trigger_at": START,
            "first_reading": FIRST_READING, "until": TRIGGER_UNTIL.get(self.scenario),
            "triggered_at": (self.applied.get("ARMED") or {}).get("tick"),
            "attack_on": bool(a is not None and a.is_on(tick)),
            "on_phases": len(a.phases) if a else 0,
            "on_ticks": a.on_ticks if a else 0,
            "urgent_ignored": a.ignored if a else 0,
            "decisions_considered": a.considered if a else 0,
            "decisions_displaced": a.displaced if a else 0,
            "robots_blocked": sum(1 for r in self.eco.fleet.all() if r.status.value == "BLOCKED"),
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
