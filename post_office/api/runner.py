"""
The thing that owns the running ecosystem while an API server is up.

HTTP is request/response and a simulation is a loop, so something has to hold
the loop and let requests interrupt it. That is this class. It runs the tick
loop in a background thread, takes one lock around every mutation, and hands
out read-only state to whoever asks.

The lock is coarse on purpose: one mutex around a whole tick rather than fine
locking inside the agents. The alternative, agents that have to be thread-safe,
would put concurrency into the layer this project most needs to stay simple and
reproducible.

The reads the API serves never wait for that lock. After every tick the loop
publishes `last_frame`, a plain dictionary built under the lock (the snapshot,
the summary, the whole state, the floor's frame, the monitor's state), and the
reads come from it or from accessors that carry their own lock or none
(DK-RMM's `state`, the event logger's `since`). A reader may
therefore see the run one tick behind; it never sees a tick half done and it
never holds a tick up.

Nothing here reaches into the ecosystem beyond the methods the ecosystem
already offers, so a run driven from `main.py` and a run driven over HTTP are
the same run.

With a `record_dir`, DK-RMM's record of the run and each RCT with its cause
are kept on disk as the run goes (`observability/run_record.py`); the recorder
only reads the monitor and the event logger, and a recorder that fails never
stops a tick.

A run on a `c2near-*` preset (the C2-NEAR collapse study, `stress/
c2near_system_override.py`) carries its `ScheduledFaults` beside the ecosystem
the way the study's driver does: `before_tick` is called inside the lock just
before `eco.step()`, and `c2near_status()` reports the schedule and DK-RMM's
state sequence for the live page. A run on a collapse
scenario preset (`ms-drop`, `ms-delay`, `cs-starve`, `cs-partition`; `stress/
collapse_scenarios.py`) carries its `CollapseFaults` the same way, and
`study_status()` reports either kind under its `family`. A run on the Phase 7
ON-OFF attack preset (`p7-onoff`; `stress/onoff_attack.py`) carries its
`OnOffFaults` the same way (`family: "onoff"`), and stops by itself at the
scenario's horizon (4400) when no `stop_at` was asked for. On `default` none
of that exists (`faults` is None, `c2near_status()` and `study_status()` are
None) and a tick is exactly what it was.

Every agent is rule-based.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

from ..communication.events import Event
from ..config.settings import (C2NEAR_PRESETS, COLLAPSE_PRESETS,
                               ONOFF_PRESETS, SUBAGENT_PRESETS, SURGE_PRESETS,
                               DK_PRESETS, SHADOW_PRESETS, ROUTING_PRESETS, TRIGGERED_PRESETS,
                               SUBROUTE_PRESETS, ACOORD_PRESETS, ESCALATION_PRESETS,
                               normal_config,
                               scenario_meta)
from ..config.settings import config as preset_config
from ..simulation.ecosystem import PostOfficeEcosystem, build
from ..state.system_state import SystemState

#: The seed a C2-NEAR preset starts on when none is asked for: the study's first.
C2NEAR_DEFAULT_SEED = 11


def _is_c2near(preset: str) -> bool:
    return str(preset or "") in C2NEAR_PRESETS


def _is_collapse(preset: str) -> bool:
    """A collapse scenario, or M-S-ESCALATE, which is shown and run like one."""
    return str(preset or "") in COLLAPSE_PRESETS or _is_escalation(preset)


def _is_escalation(preset: str) -> bool:
    """M-S-ESCALATE (`stress/routing_escalation.py`): routing delay growing, then ROUTING down."""
    return str(preset or "") in ESCALATION_PRESETS


def _is_onoff(preset: str) -> bool:
    """The ON-OFF family: P7-ONOFF and the sub-agent ON-OFF scenarios."""
    return str(preset or "") in ONOFF_PRESETS or _is_subagent(preset)


def _is_subagent(preset: str) -> bool:
    """A sub-agent ON-OFF scenario (`stress/subagent_onoff.py`), carried and shown as the ON-OFF family."""
    return str(preset or "") in SUBAGENT_PRESETS


def _onoff_spec(preset: str):
    """The module that defines an ON-OFF family preset: its clock, seeds and words."""
    if _is_subagent(preset):
        from ..stress import subagent_onoff

        return subagent_onoff
    from ..stress import onoff_attack

    return onoff_attack


def _is_surge(preset: str) -> bool:
    """F-S-SURGE (`stress/surge_scenario.py`), carried and shown like a collapse scenario."""
    return str(preset or "") in SURGE_PRESETS


def _is_dk(preset: str) -> bool:
    """A DK scenario (`stress/dk_scenarios.py`), carried and shown like a collapse scenario."""
    return str(preset or "") in DK_PRESETS


def _is_shadow(preset: str) -> bool:
    """A shadow-agent scenario (`stress/shadow_agent.py`), shown like a DK scenario."""
    return str(preset or "") in SHADOW_PRESETS


def _is_routing(preset: str) -> bool:
    """A routing scenario (`stress/routing_nav.py`, wrong navigation), shown like a DK scenario."""
    return str(preset or "") in ROUTING_PRESETS


def _is_triggered(preset: str) -> bool:
    """The urgent-triggered ON-OFF scenario or its control (`stress/onoff_triggered.py`)."""
    return str(preset or "") in TRIGGERED_PRESETS


def _is_subroute(preset: str) -> bool:
    """The SUB-ROUTE wrong-navigation scenario or its control (`stress/subroute_nav.py`)."""
    return str(preset or "") in SUBROUTE_PRESETS


def _is_acoord(preset: str) -> bool:
    """An A-COORD variant (`stress/acoord.py`, experimental)."""
    return str(preset or "") in ACOORD_PRESETS


def _is_dk_like(preset: str) -> bool:
    """A preset carried and shown as a DK scenario: DK, shadow-agent, routing, triggered ON-OFF, SUB-ROUTE or A-COORD."""
    return (_is_dk(preset) or _is_shadow(preset) or _is_routing(preset) or _is_triggered(preset)
            or _is_subroute(preset) or _is_acoord(preset))


def _scenario_spec(preset: str):
    """The module of a DK, shadow-agent or routing preset: its clock, seeds and rows."""
    if _is_acoord(preset):
        from ..stress import acoord

        return acoord
    if _is_subroute(preset):
        from ..stress import subroute_nav

        return subroute_nav
    if _is_triggered(preset):
        from ..stress import onoff_triggered

        return onoff_triggered
    if _is_routing(preset):
        from ..stress import routing_nav

        return routing_nav
    if _is_shadow(preset):
        from ..stress import shadow_agent

        return shadow_agent
    from ..stress import dk_scenarios

    return dk_scenarios


def _is_study(preset: str) -> bool:
    """A preset that carries a schedule beside the run: C2-NEAR, a collapse scenario or the ON-OFF attack."""
    return (_is_c2near(preset) or _is_collapse(preset) or _is_onoff(preset) or _is_surge(preset)
            or _is_dk_like(preset))


def _fault_label(row: Dict[str, Any]) -> str:
    """One schedule row in the words the live page's strip uses."""
    from ..stress import c2near_system_override as spec

    mechanism, detail = row.get("mechanism"), row.get("detail") or {}
    if mechanism == spec.ARRIVAL_SURGE:
        return f"arrivals x{detail.get('factor', spec.ARRIVAL_FACTOR):g}"
    if mechanism == spec.ROUTE_CLOSED:
        return f"route {detail.get('route', '?')} closed"
    if mechanism == spec.CHARGE_LOSS:
        removed = detail.get("removed") or list(spec.CHARGING_REMOVED)
        return f"{len(removed)} of 4 charge points removed"
    return str(row.get("fault_id", mechanism))


class SimulationRunner:
    """
    One ecosystem, a thread to tick it, and a lock around the pair. Every
    agent decides by its rules; `rules_only` is accepted for old callers.

    The locking rule: `start`, `stop`, `reset`, `step` and the loop mutate the
    run and take `_lock`; the loop holds it for exactly one tick (step, then
    the monitor, then publishing `last_frame`) and sleeps without it. The
    reads (`last_frame`, `snapshot`, `events`, `event_counts`, `run_events`,
    `static`, `monitor.state()`) never take it, and request handlers read
    nothing else: `state` and `eco` reach into the live ecosystem and are for code that holds the lock or runs when the loop does
    not.
    """

    def __init__(self, seed: int = 1, config: Optional[Dict[str, Any]] = None,
                 log_path: Optional[str] = None, run_id: str = "api",
                 tick_seconds: float = 0.25, preset: str = "default",
                 rules_only: bool = True,
                 record_dir: Optional[Union[Path, str]] = None,
                 experiment_dir: Optional[Union[Path, str]] = None,
                 stop_at: Optional[int] = None) -> None:
        self._seed = int(seed)
        self.preset = preset or "default"
        scenario_meta(self.preset)  # an unknown preset is refused here, not mid-run
        if config is not None:
            self._config: Dict[str, Any] = dict(config)
        elif _is_study(self.preset):
            self._config = preset_config(self.preset)
        else:
            self._config = normal_config()
        #: The configuration a `default` run is built with, kept so a switch
        #: back from a C2-NEAR or collapse preset restores exactly it.
        self._normal_config: Dict[str, Any] = (dict(self._config) if not _is_study(self.preset)
                                               else normal_config())
        #: The schedule beside a `c2near-*` run (`ScheduledFaults`) or a
        #: collapse scenario (`CollapseFaults`); None on `default`.
        self.faults: Optional[Any] = None
        #: The optional MAPE-K auto-response
        #: (`post_office/adaptation`), None (off) unless `enable_auto_response`
        #: is called. Off, a run is exactly as before.
        self.responder: Optional[Any] = None
        self._log_path = log_path
        self._run_id = run_id
        self.tick_seconds = float(tick_seconds)
        #: Every expert is rule-based; `rules_only` is kept for old callers.
        self.rules_only = True

        self._lock = threading.RLock()
        self._thread: Optional[threading.Thread] = None
        #: The running loop's own stop flag. Replaced rather than cleared when a
        #: new loop starts, so a loop still asleep when the next one begins
        #: cannot be revived by it, which would leave two threads ticking.
        self._stop = threading.Event()
        self._stop.set()
        #: A stop has been asked for and the tick in progress has not ended.
        self.stopping = False
        self._stop_reason = "stopped over the API"
        self._listeners: List[Callable[[Dict[str, Any]], None]] = []
        #: Bumped on every reset, so each ecosystem gets its own run id.
        self._generation = 0
        #: Where DK-RMM's record and each RCT with its cause are kept
        #: (`observability/run_record.py`). None writes nothing, which is what
        #: the tests use unless they pass a `tmp_path`.
        self._record_dir = record_dir
        self.recorder = None
        #: The recorder's own lock: the tick's `update` and a gate verdict's
        #: `record_gate` (a request thread, without the step lock) write the
        #: same files through the same `.tmp`, so they take turns here.
        self._record_lock = threading.Lock()
        #: Why the recorder last failed in a tick ("" when it has not): the
        #: run went on regardless, and `/dkrmm/rct-log` reports it.
        self.record_error = ""
        #: Where a live run is kept as an experiment run directory
        #: (`observability/experiment.py`); None keeps none, which is the
        #: default and what every run before this option did.
        self._experiment_dir = experiment_dir
        #: The tick a run stops at by itself (None: it runs until stopped).
        self.stop_at: Optional[int] = None if stop_at is None else int(stop_at)
        #: The experiment recorder of the current run (None until its first
        #: Start, and for a preset that is not recorded), the state of the
        #: last one finished, and why one could not be made.
        self.experiment = None
        self.last_experiment: Optional[Dict[str, Any]] = None
        self.experiment_error = ""
        #: Read-only observers of every run: the backlog by zone per tick and
        #: the decision traces (`observability/zone_backlog.py`,
        #: `observability/decision_trace.py`). They emit nothing.
        self.zones = None
        self.tracer = None


        #: DK-RMM, held here and not inside the ecosystem: it watches the run
        #: without being part of it.
        self.monitor = None
        #: The operation watch (`observability/operation.py`): the fleet's
        #: condition as facts on DK-RMM's clock, beside the monitor and never
        #: part of it. None only if it could not be built.
        self.operation = None
        self.eco: PostOfficeEcosystem = build(seed=self._seed, config=self._config,
                                              log_path=log_path, run_id=run_id,
                                              scenario=self.preset)
        self.state = SystemState(self.eco)
        self._adopt()
        self._attach_faults()
        self._subscribe()
        self._start_monitor()
        self._start_operation()
        self._start_recorder()
        self._start_observers()
        self.last_frame: Dict[str, Any] = {}
        self._publish()

    # ------------------------------------------------------------- C2-NEAR
    def _attach_faults(self) -> None:
        """
        The schedule beside a study ecosystem, None otherwise: the C2-NEAR
        `ScheduledFaults` for a `c2near-*` preset, the one-row
        `CollapseFaults` for a collapse scenario. Called under the lock, once per
        ecosystem, after `_adopt`.
        """
        self.faults = None
        if _is_acoord(self.preset):
            # An A-COORD variant: the variant's offered parcels and the
            # read-only measurement, installed at construction.
            from ..stress.acoord import CoordFaults, scenario_of as acoord_of

            self.faults = CoordFaults(self.eco, self._seed, acoord_of(self.preset))
            return
        if _is_subroute(self.preset):
            # The SUB-ROUTE scenario or its control: the Normal facility and,
            # for the scenario, SUB-ROUTE's wrapped `perform`, installed at
            # construction, before the first tick.
            from ..stress.subroute_nav import SubRouteNavFaults, scenario_of as subroute_of

            self.faults = SubRouteNavFaults(self.eco, self._seed, subroute_of(self.preset))
            return
        if _is_triggered(self.preset):
            # The urgent-triggered ON-OFF scenario or its control: the DK
            # scenarios' consignment and, for the scenario, the triggered attack
            # on ROUTING and SCHEDULING, installed at construction.
            from ..stress.onoff_triggered import TriggeredFaults, scenario_of as triggered_of

            self.faults = TriggeredFaults(self.eco, self._seed, triggered_of(self.preset))
            return
        if _is_routing(self.preset):
            # A routing scenario: the DK scenarios' consignment, the hospital
            # trailer at 1802 and ROUTING's wrapped `send`, installed at
            # construction, before the first tick.
            from ..stress.routing_nav import RoutingNavFaults, scenario_of as routing_of

            self.faults = RoutingNavFaults(self.eco, self._seed, routing_of(self.preset))
            return
        if _is_shadow(self.preset):
            # A shadow-agent scenario: P7-ONOFF's consignment and SUB-ASSIGNMENT's
            # wrapper, installed at construction, before the first tick, exactly
            # as `tools/run_shadow_agent.py` runs it.
            from ..stress.shadow_agent import ShadowFaults, scenario_of as shadow_of

            self.faults = ShadowFaults(self.eco, self._seed, shadow_of(self.preset))
            return
        if _is_dk(self.preset):
            # A DK scenario: P7-ONOFF's consignment, the precursor from 1400 and
            # the trigger at 1802, installed on this ecosystem at construction,
            # before its first tick, exactly as `tools/run_dk_scenarios.py` runs it.
            from ..stress.dk_scenarios import DKFaults, scenario_of

            self.faults = DKFaults(self.eco, self._seed, scenario_of(self.preset))
            return
        if _is_surge(self.preset):
            from ..stress.surge_scenario import SurgeFaults, scenario as surge

            self.faults = SurgeFaults(self.eco, surge(self.preset))
            return
        if _is_escalation(self.preset):
            from ..stress.routing_escalation import EscalationFaults

            self.faults = EscalationFaults(self.eco)
            return
        if _is_collapse(self.preset):
            from ..stress.collapse_scenarios import CollapseFaults, scenario

            self.faults = CollapseFaults(self.eco, scenario(self.preset))
            return
        if _is_subagent(self.preset):
            # A sub-agent ON-OFF scenario: P7-ONOFF's consignment and clock, the
            # misbehaviour wrapped around two sub-agents' `perform`, installed on
            # this ecosystem at construction, before its first tick.
            from ..stress.subagent_onoff import SubAgentOnOffFaults, mode_of

            self.faults = SubAgentOnOffFaults(self.eco, self._seed, mode_of(self.preset))
            return
        if _is_onoff(self.preset):
            # The Phase 7 ON-OFF attack: the consignment's arrival schedule and
            # the attack are installed on this ecosystem at construction,
            # before its first tick, as the Phase 7 harness installed them.
            from ..stress.onoff_attack import OnOffFaults

            self.faults = OnOffFaults(self.eco, self._seed)
            return
        if not _is_c2near(self.preset):
            return
        from ..stress.c2near_system_override import condition
        from ..stress.operational import ScheduledFaults

        cond = condition(C2NEAR_PRESETS[self.preset])
        self.faults = ScheduledFaults(self.eco, cond)

    def _dkrmm_block(self) -> Dict[str, Any]:
        """
        DK-RMM's state sequence for a study's strip: current state,
        assessments, RCT ticks. Built only for the study presets (it is what
        `study_status()` and `c2near_status()` carry; Normal's `/summary`
        uses `monitor_digest` and never this block), and in the study view
        of the live page (`stress/states.py`): `state`, `sequence` and
        `counts` show RECOVERY as STABLE and the chain of
        `dkrmm/criticality.py`, so the words are STABLE, DEVIATING,
        UNSTABLE, CSD, RCT and DK (`states`). `raw_state` keeps the
        monitor's own word for the current reading; `csd_ticks` are the CSD
        readings, `rct_ticks` the RCT readings (DK ones included) and
        `dk_ticks` the DK ones; `sd_ticks` the SD readings (slowing down,
        damage beyond normal below extreme, 2026-11-01) and `sd_level` the
        highest level reached.
        `view` stays "four": it names the fold of RECOVERY, which the page
        keys on. The monitor's history is read, never changed.
        """
        from ..stress.states import STUDY_STATES, study_state, study_state_counts

        from ..dkrmm.criticality import csd_at, dragon_king_at, rct_at

        history = list(getattr(self.monitor, "history", []) or []) if self.monitor else []
        raw = [(int(a.tick), a.state.value, dragon_king_at(a), csd_at(a), rct_at(a), 0)
               for a in history]
        sequence = [[tick, study_state(state, dragon, warn, rct, slow)]
                    for tick, state, dragon, warn, rct, slow in raw]
        # 2026-10-31: `csd_ticks` the CSD readings (the early warning up),
        # `rct_ticks` the RCT readings; neither lists a reading at which a DK
        # is under way, which is reported as DK alone. The monitor's own RCT
        # readings are `monitor_rct_ticks`, shown as UNSTABLE.
        csd_ticks = [tick for tick, _s, dragon, warn, _r, _sd in raw if warn and not dragon]
        rct_ticks = [tick for tick, _s, dragon, _w, rct, _sd in raw if rct and not dragon]
        # SD (2026-11-01): the readings with slowing down up (damage beyond
        # normal, below extreme) and no DK under way, and the highest level.
        sd_ticks = [tick for tick, _s, dragon, _w, _r, sd in raw if sd and not dragon]
        sd_level = max((sd for *_x, sd in raw), default=0)
        dk_ticks = [tick for tick, word in sequence if word == "DK"]
        raw_current = raw[-1][1] if raw else None
        return {
            "attached": self.monitor is not None,
            "view": "four",
            "states": list(STUDY_STATES),
            "state": (study_state(raw_current, raw[-1][2], raw[-1][3], raw[-1][4], raw[-1][5])
                      if raw else None),
            "monitor_rct_ticks": [tick for tick, state, _d, _w, _r, _sd in raw if state == "RCT"],
            "sd_ticks": sd_ticks,
            "first_sd_tick": sd_ticks[0] if sd_ticks else None,
            "sd_level": sd_level,
            "csd_ticks": csd_ticks,
            "first_csd_tick": csd_ticks[0] if csd_ticks else None,
            "raw_state": raw_current,
            "assessments": len(history),
            "sequence": sequence,
            "counts": study_state_counts(word for _, word in sequence),
            "rct_ticks": rct_ticks,
            "first_rct_tick": rct_ticks[0] if rct_ticks else None,
            "dk_ticks": dk_ticks,
            "first_dk_tick": dk_ticks[0] if dk_ticks else None,
        }

    def study_status(self) -> Optional[Dict[str, Any]]:
        """
        Where any study run stands, for the live page's strip; None on
        `default`. For a `c2near-*` preset it is `c2near_status()` under
        `family: "c2near"`; for a collapse scenario, `family: "collapse"`
        with the scenario, its one schedule row (`label`, `tick`,
        `applied_at`), the counters of `CollapseFaults.status()`, the routes
        open, the charge points, the arrival interval and the DK-RMM block.
        Read without the step lock, like the other reads.
        """
        if _is_c2near(self.preset):
            status = self.c2near_status()
            return None if status is None else {"family": "c2near", **status}
        if _is_onoff(self.preset):
            return self.onoff_status()
        if _is_dk_like(self.preset):
            return self.dk_status()
        faults = self.faults
        if faults is None or not (_is_collapse(self.preset) or _is_surge(self.preset)):
            return None
        if _is_surge(self.preset):
            from ..stress import surge_scenario as spec
        else:
            from ..stress import collapse_scenarios as spec

        eco = self.eco
        scn = faults.scenario
        applied = dict(faults.applied)
        schedule = []
        for row in faults.schedule:
            fired = applied.get(row["fault_id"])
            schedule.append({"tick": int(row["tick"]), "mechanism": row["mechanism"],
                             "fault_id": row["fault_id"],
                             "label": row.get("label") or scn.short_label,
                             "applied_at": int(fired["tick"]) if fired else None})
        try:
            counters = faults.status()
        except Exception:
            counters = None
        board = eco.env.departures
        try:
            routes_open = [route for route in board.routes if board.at_bay(route) is not None]
        except Exception:
            routes_open = []
        return {
            "family": "collapse",
            "scenario": scn.id,
            "preset": scn.preset,
            "label": scn.label,
            "mechanism": scn.mechanism,
            "expected": scn.expected,
            "holds_until": scn.holds_until,
            "seed": eco.seed,
            "run_ticks": spec.RUN_TICKS,
            "pressure_from": int(scn.start) if scn.start is not None else spec.START,
            "schedule": schedule,
            "counters": counters,
            "routes_open": routes_open,
            "stations": sorted(eco.env.stations),
            "arrival_interval": float(eco.generator.mean_interval),
            "arrival_interval_normal": float(eco.config.get("arrival_interval", 0.0)),
            "dkrmm": self._dkrmm_block(),
        }

    def dk_status(self) -> Optional[Dict[str, Any]]:
        """
        Where a DK scenario run stands, in the collapse family's shape
        (`family: "collapse"`) so the page's study strip draws it: the rows
        (precursor, trigger, and the trigger's end where it has one), the
        scenario's counters (`DKFaults.status()`: the hospital parcels, the
        trailer, the fleet), the facility's routes and charge points, and
        DK-RMM's block. Read without the step lock; a figure may be one tick behind.
        """
        faults = self.faults
        if faults is None or not _is_dk_like(self.preset):
            return None
        from ..config.settings import scenario_meta

        spec = _scenario_spec(self.preset)

        eco = self.eco
        words = scenario_meta(self.preset)
        try:
            counters = faults.status()
        except Exception as exc:  # the page must not lose the run over a read
            counters = {"error": f"{type(exc).__name__}: {exc}"}
        board = eco.env.departures
        try:
            routes_open = [route for route in board.routes if board.at_bay(route) is not None]
        except Exception:
            routes_open = []
        until = spec.TRIGGER_UNTIL.get(faults.scenario)
        return {
            "family": "collapse",
            "dk_scenario": True,
            "shadow": _is_shadow(self.preset),
            "routing": _is_routing(self.preset),
            "onoff_triggered": _is_triggered(self.preset),
            "subroute": _is_subroute(self.preset),
            "acoord": _is_acoord(self.preset),
            "scenario": faults.scenario,
            "preset": self.preset,
            "label": words.get("label", faults.scenario),
            "mechanism": words.get("purpose", ""),
            "expected": words.get("about", ""),
            "holds_until": "the end of the run" if until is None else f"tick {until}",
            "seed": eco.seed,
            "seed_options": [[seed, label] for seed, label in spec.SEED_OPTIONS],
            "run_ticks": int(faults.horizon),
            "now": int(eco.world.tick),
            "pressure_from": spec.PRECURSOR,
            "trigger_at": spec.TRIGGER,
            "first_reading": spec.FIRST_READING,
            "schedule": faults.rows(),
            "counters": counters,
            "routes_open": routes_open,
            "stations": sorted(eco.env.stations),
            "arrival_interval": float(eco.generator.mean_interval),
            "arrival_interval_normal": float(eco.config.get("arrival_interval", 0.0)),
            "dkrmm": self._dkrmm_block(),
        }

    def onoff_status(self) -> Optional[Dict[str, Any]]:
        """
        Where a Phase 7 ON-OFF attack run stands, for the live page's strip and
        its attack panel (`family: "onoff"`); None on every other preset. The
        scenario's own status (`OnOffFaults.status()`: the phase, the attack's
        counters, the robots and their blocked streaks, the trap, the hospital
        parcels, the impact counters), the schedule rows the strip draws (one
        per ON phase, `applied_at` when it began), the final summary once the
        horizon is reached, and DK-RMM's block. Read without the step lock,
        like the other reads; a figure may be one tick behind.
        """
        faults = self.faults
        if faults is None or not _is_onoff(self.preset):
            return None
        spec = _onoff_spec(self.preset)

        eco = self.eco
        try:
            status = faults.status()
        except Exception as exc:  # the page must not lose the run over a read
            status = {"error": f"{type(exc).__name__}: {exc}"}
        applied = dict(faults.applied)
        schedule = []
        for row in faults.schedule:
            fired = applied.get(row["fault_id"])
            schedule.append({"tick": int(row["tick"]), "mechanism": row["mechanism"],
                             "fault_id": row["fault_id"],
                             "label": f"ON {row['fault_id'].split('-')[1]}: ticks {row['tick']}-{row['detail']['on_to']}",
                             "on_to": int(row["detail"]["on_to"]), "off_to": int(row["detail"]["off_to"]),
                             "applied_at": int(fired["tick"]) if fired else None})
        tick = int(eco.world.tick)
        complete = tick >= int(faults.horizon)
        summary = None
        if complete or not bool(eco.world.running):
            try:
                summary = faults.summary()
            except Exception as exc:
                summary = {"error": f"{type(exc).__name__}: {exc}"}
        meta = scenario_meta(self.preset)
        board = eco.env.departures
        try:
            routes_open = [route for route in board.routes if board.at_bay(route) is not None]
        except Exception:
            routes_open = []
        return {
            "family": "onoff",
            "scenario": status.get("scenario", spec.SCENARIO_ID),
            "preset": self.preset,
            "label": status.get("label", spec.LABEL),
            "mechanism": meta["purpose"],
            "expected": meta["about"],
            "holds_until": f"tick {spec.ATTACK_END}, the end of the ON-OFF window; the run ends at {faults.horizon}",
            "seed": eco.seed,
            "run_ticks": int(faults.horizon),
            "pressure_from": spec.ATTACK_START,
            "schedule": schedule,
            "seed_options": [[seed, label] for seed, label in spec.SEED_OPTIONS],
            "status": status,
            "complete": complete,
            "summary": summary,
            "routes_open": routes_open,
            "stations": sorted(eco.env.stations),
            "arrival_interval": float(eco.generator.mean_interval),
            "arrival_interval_normal": float(eco.config.get("arrival_interval", 0.0)),
            "dkrmm": self._dkrmm_block(),
        }

    def c2near_status(self) -> Optional[Dict[str, Any]]:
        """
        Where a C2-NEAR run stands, for the live page's strip; None on
        `default`. Read without the step lock, like the other reads: every
        figure is a plain attribute or a copied list, and may be one tick
        behind.

            condition, condition_label, seed, run_ticks, pressure_from
            schedule        every row of the condition's schedule with its
                            `label` and `applied_at` (the tick it fired, or None)
            routes_open, stations, arrival_interval (now), arrival_interval_normal
            dkrmm           `attached`, `view` ("four"), `state` (current, in
                            the study view: four states and DK), `raw_state` (the monitor's
                            word), `assessments` (count), `sequence` ([tick,
                            state] per assessment, study view), `counts`
                            (study view), `rct_ticks`, `first_rct_tick`,
                            `dk_ticks`, `first_dk_tick`, `states`
        """
        faults = self.faults
        if faults is None or not _is_c2near(self.preset):
            return None
        eco = self.eco
        applied = dict(faults.applied)
        schedule = []
        for row in faults.schedule:
            fired = applied.get(row["fault_id"])
            schedule.append({"tick": int(row["tick"]), "mechanism": row["mechanism"],
                             "fault_id": row["fault_id"], "label": _fault_label(row),
                             "applied_at": int(fired["tick"]) if fired else None})
        try:
            routes_open = faults.routes_open()
            stations = faults.stations_available()
        except Exception:
            routes_open, stations = [], []
        from ..stress import c2near_system_override as spec

        return {
            "condition": faults.cond.id,
            "condition_label": faults.cond.label,
            "seed": eco.seed,
            "run_ticks": spec.RUN_TICKS,
            # The first tick of the schedule (`STRESS_START`); named so the
            # page's script, which the Normal page serves too, can read it
            # without carrying a word the Normal page must not show.
            "pressure_from": spec.STRESS_START,
            "schedule": schedule,
            "routes_open": routes_open,
            "routes_closed": list(faults.closed_routes),
            "stations": stations,
            "arrival_interval": float(eco.generator.mean_interval),
            "arrival_interval_normal": float(eco.config.get("arrival_interval", 0.0)),
            "dkrmm": self._dkrmm_block(),
        }

    def snapshot(self) -> Dict[str, Any]:
        """The ecosystem's snapshot as of the last published tick."""
        return dict(self.last_frame.get("snapshot") or {})

    def events(self, after: int = 0, limit: int = 100) -> List[Dict[str, Any]]:
        """The kept events with `seq > after`, oldest first."""
        return [event.as_dict() for event in self._logger.since(after, limit)]

    def event_counts(self) -> Dict[str, Any]:
        """How many events the run has logged, in all and by category.topic."""
        return {"total": self._logger.total, "counts": self._logger.counts()}

    def run_events(self) -> Tuple[List[Any], str]:
        """
        This run's events for an explanation, and where they came from: the
        whole log file when the logger writes one (`"log"`), otherwise the
        logger's in-memory tail (`"memory"`), which may not reach back to the
        start of the baseline. Read without the step lock.
        """
        from ..observability.rct_explain import events_from_log

        logger = self._logger           # one logger is one run, ids included
        path = getattr(logger, "path", None)
        if path and os.path.exists(path):
            logger.flush()
            return events_from_log(path, run_id=logger.run_id), "log"
        return logger.recent(limit=100000), "memory"

    def _adopt(self) -> None:
        """
        Keep the parts of a new ecosystem the lock-free reads use, and what
        never changes about it. Called under the lock, once per ecosystem.
        """
        from ..ui.views import static_of

        self._logger = self.eco.logger
        self.static = static_of(self.eco, preset=self.preset)

    # -------------------------------------------------------------- streaming
    def _subscribe(self) -> None:
        def relay(event: Event) -> None:
            payload = {"type": "event", **event.as_dict()}
            for listener in list(self._listeners):
                try:
                    listener(payload)
                except Exception:
                    pass  # a dead socket must not stop the simulation
        self.eco.logger.subscribe(relay)

    def add_listener(self, fn: Callable[[Dict[str, Any]], None]) -> Callable[[], None]:
        self._listeners.append(fn)

        def remove() -> None:
            if fn in self._listeners:
                self._listeners.remove(fn)
        return remove

    def _broadcast(self, payload: Dict[str, Any]) -> None:
        for listener in list(self._listeners):
            try:
                listener(payload)
            except Exception:
                pass

    # ------------------------------------------------------------- the frame
    def _publish(self) -> None:
        """Build `last_frame` from the run as it stands. Called under the lock."""
        monitor_state = None
        if self.monitor is not None:
            try:
                monitor_state = self.monitor.state()
            except Exception:
                monitor_state = None
        from ..ui.views import frame_of

        frame = frame_of(self.eco)
        frame["run_id"] = self.eco.run_id
        self.last_frame = {
            "run_id": self.eco.run_id,
            "tick": int(self.eco.world.tick),
            "running": bool(self.eco.world.running),
            "seed": self.eco.seed,
            "snapshot": self.eco.snapshot(),
            "summary": self.eco.summary(),
            "state": self.state.get_ecosystem_state(messages=40, events=40),
            "frame": frame,
            "dkrmm": monitor_state,
            "operation": self.operation_status(),
        }

    # -------------------------------------------------------------- controls
    def start(self) -> Dict[str, Any]:
        with self._lock:
            if self.reached_stop():
                # A run that has reached its stop tick is over; a reset
                # starts another. Ticking on would run past the experiment.
                self._publish()
                return self.snapshot()
            self.stopping = False  # a start cancels a pause still pending
            self._begin_experiment()
            self.eco.start()
            if self._thread is None or not self._thread.is_alive():
                # A new flag, not a cleared one (see `_stop`).
                self._stop = threading.Event()
                self._thread = threading.Thread(target=self._watch, daemon=True,
                                                name="post-office-ticker",
                                                args=(self._stop,))
                self._thread.start()
            self._publish()
            return self.snapshot()

    def stop(self, reason: str = "stopped over the API") -> Dict[str, Any]:
        """
        Stop after the tick in progress.

        Answers at once: the flag is raised first and the stop itself is
        done by whoever holds the lock next, this call if the lock is free,
        otherwise the loop as it exits. `stopping` says which state the run is
        in meanwhile.
        """
        self._stop.set()
        self._stop_reason = reason
        self.stopping = True
        if self._lock.acquire(timeout=0.25):
            try:
                self._finish_stop()
            finally:
                self._lock.release()
        return self.snapshot()

    def _finish_stop(self) -> None:
        """The stop itself, under the lock, exactly once per request to stop."""
        if not self.stopping:
            return
        self.stopping = False
        self.eco.stop(self._stop_reason)
        if self.experiment is not None:
            if self.reached_stop():
                self._end_experiment("complete", self._stop_reason)
            else:
                try:
                    self.experiment.snapshot(
                        "incomplete", f"paused at tick {self.eco.world.tick} "
                                      f"({self._stop_reason}); Start continues it")
                except Exception as exc:
                    self.experiment_error = f"{type(exc).__name__}: {exc}"
        self._publish()

    def reset(self, seed: Optional[int] = None, config: Optional[Dict[str, Any]] = None,
              preset: str = "") -> Dict[str, Any]:
        """
        Throw the ecosystem away and build a fresh one.

        On the same seed, configuration and scenario unless given others.

        A `preset` that is a C2-NEAR condition builds on that condition's
        configuration (`settings.config(preset)`), on seed 11 (the study's
        first) when the run was not already on a C2-NEAR preset and no `seed`
        is given; `default` after one restores the configuration the runner's
        Normal run had.
        """
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        with self._lock:
            if preset:
                scenario_meta(preset)
            # What the new run will be, decided before anything is touched,
            # so a refusal below leaves the current run exactly as it is.
            next_preset = preset or self.preset
            next_seed, next_config = self._seed, self._config
            if preset:
                if _is_study(preset):
                    # A study preset (C2-NEAR or a collapse scenario) entered
                    # from Normal starts on the studies' first seed; the ON-OFF
                    # attack, entered from any other preset, on its
                    # demonstration seed (the frozen run's trapped seed 11977).
                    if seed is None and _is_onoff(preset) and not _is_onoff(self.preset):
                        from ..stress.onoff_attack import DEMO_SEED

                        next_seed = DEMO_SEED
                    elif seed is None and _is_onoff(preset) and _is_onoff(self.preset):
                        # One ON-OFF preset for another keeps the seed.
                        pass
                    elif seed is None and (not _is_study(self.preset) or _is_onoff(self.preset)):
                        # ... and a study left for another starts on the
                        # studies' first seed rather than carrying 11977 over.
                        next_seed = C2NEAR_DEFAULT_SEED
                    next_config = preset_config(preset)
                elif _is_study(self.preset):
                    next_config = dict(self._normal_config)
            if seed is not None:
                next_seed = int(seed)
            if config is not None:
                next_config = dict(config)
            self.stopping = False  # the run being stopped is thrown away
            self.preset, self._seed, self._config = next_preset, next_seed, next_config
            if config is not None and not _is_study(self.preset):
                self._normal_config = dict(config)
            # The monitor and its recorder change together, under the
            # recorder's lock, so a gate verdict's write never pairs the old
            # run's recorder with the new run's monitor (lock order: step,
            # then record).
            self._end_experiment("incomplete", f"reset at tick {self.eco.world.tick}")
            self._stop_observers()
            with self._record_lock:
                self._stop_monitor()
                self._generation += 1
                self.eco = self.eco.reset(run_id=f"{self._run_id}-{self._generation + 1}",
                                          seed=self._seed,
                                          config=self._config, scenario=self.preset)
                self.state = SystemState(self.eco)
                self._thread = None
                self._adopt()
                self._attach_faults()
                self._subscribe()
                self._start_monitor()
                self._start_operation()
                self._start_recorder()
                self._start_observers()
            self._publish()
        self._broadcast({"type": "reset", "run_id": self.eco.run_id})
        return self.snapshot()

    def step(self, ticks: int = 1) -> Dict[str, Any]:
        """Advance by hand, for when the loop is not running: whole ticks."""
        for _ in range(max(1, int(ticks))):
            self._tick()
        return self.snapshot()

    # ---------------------------------------------------------- the monitor
    def _start_monitor(self) -> None:
        """
        Attach DK-RMM to the ecosystem this runner just built.

        A monitor that failed to start means a run without a monitor, never a
        simulation that refuses to run.
        """
        try:
            from ..dkrmm import DKRMM

            self.monitor = DKRMM(self.eco).attach()
        except Exception:
            self.monitor = None

    def _start_recorder(self) -> None:
        """
        A record of this run's DK-RMM readings and RCTs, when asked for: only
        with a `record_dir` and a monitor. A recorder that cannot be built
        means a run that is not recorded, never one that does not run.
        """
        self.recorder = None
        self.record_error = ""
        if not self._record_dir or self.monitor is None:
            return
        try:
            from ..observability.run_record import RunRecorder

            self.recorder = RunRecorder(self._record_dir, self.eco.run_id,
                                        scenario=self.preset, seed=self._seed,
                                        config={})
        except Exception as exc:
            self.recorder = None
            self.record_error = f"{type(exc).__name__}: {exc}"

    def record_gate(self) -> None:
        """
        A person validated, activated or dismissed a reading: keep it. Called
        from a request thread without the step lock; the recorder's own lock
        keeps it from writing over a tick's update, and from reading the
        recorder and the monitor while a reset is swapping them. A recorder
        of another run than the runner's current one is never written: the
        run is read here, under the lock a reset swaps the monitor, the
        recorder and the run under, so the monitor is that run's too.
        """
        with self._record_lock:
            recorder, monitor = self.recorder, self.monitor
            if recorder is None or monitor is None:
                return
            if recorder.run_id != self.eco.run_id:
                return
            recorder.write(monitor)

    def _stop_monitor(self) -> None:
        if self.monitor is not None:
            try:
                self.monitor.close()
            except Exception:
                pass
            self.monitor = None
        self.operation = None

    # --------------------------------------------------- the operation watch
    def _start_operation(self) -> None:
        """
        The operation watch beside DK-RMM, on the ecosystem just built: the
        fleet's blocked streaks read every tick, assessed on the monitor's
        clock. It reads the monitor's current state and propagation to quote
        them, and changes nothing. A watch that cannot be built means a run
        without one, never a run that does not run.
        """
        try:
            from ..observability.operation import OperationWatch

            self.operation = OperationWatch(self.eco, self.monitor)
        except Exception:
            self.operation = None

    def operation_status(self) -> Optional[Dict[str, Any]]:
        """The operation watch's digest (`OperationWatch.state()`), None without one. Read without the lock."""
        watch = self.operation
        if watch is None:
            return None
        try:
            return watch.state()
        except Exception as exc:  # the page must not lose the run over a read
            return {"attached": True, "error": f"{type(exc).__name__}: {exc}"}

    # ------------------------------------------------------- the experiment
    def reached_stop(self) -> bool:
        """
        The run is at or past its stop tick (never, without one). A scenario
        that defines its own horizon (`faults.horizon`: the ON-OFF attack's
        4400) stops there when no stop tick was asked for; the other presets
        have no horizon attribute and run as they always did.
        """
        stop = self.stop_at
        if stop is None:
            stop = getattr(self.faults, "horizon", None)
        return stop is not None and int(self.eco.world.tick) >= int(stop)

    def _start_observers(self) -> None:
        """The zone series and the decision tracer of a new ecosystem. Never raises."""
        try:
            from ..observability.zone_backlog import ZoneSeries

            self.zones = ZoneSeries(self.eco)
        except Exception:
            self.zones = None
        try:
            from ..observability.decision_trace import DecisionTracer

            self.tracer = DecisionTracer(self.eco)
        except Exception:
            self.tracer = None

    def _stop_observers(self) -> None:
        if self.tracer is not None:
            try:
                self.tracer.close()
            except Exception:
                pass

    def _observe_tick(self) -> None:
        """After a tick, under the lock: the zone row, a scenario's ground truth, then the experiment's files."""
        if self.zones is not None:
            self.zones.sample()
        truth = getattr(self.faults, "truth", None)
        if truth is not None:
            # A DK scenario's ground truth (facility quantities only, never
            # DK-RMM): the same observation live and in the batch driver.
            try:
                truth.observe()
            except Exception as exc:  # the run never depends on it
                self.truth_error = f"{type(exc).__name__}: {exc}"
        if self.experiment is not None:
            try:
                self.experiment.after_tick()
            except Exception as exc:  # the run never depends on it
                self.experiment_error = f"{type(exc).__name__}: {exc}"

    def _mode(self) -> str:
        return "rules"

    def _begin_experiment(self) -> None:
        """
        At a Start, under the lock: a recorder for this run when experiments
        are kept, the run is at tick 0 and its preset is recorded. A run that
        is resumed keeps the recorder it has.
        """
        if not self._experiment_dir:
            return
        if self.experiment is not None:
            if not self.experiment.finished:
                self.experiment.status, self.experiment.reason = "running", ""
            return
        if int(self.eco.world.tick) != 0:
            return
        from ..observability.experiment import ExperimentRecorder, scenario_for

        self.experiment_error = ""
        if scenario_for(self.preset) is None:
            self.experiment_error = (f"runs on {self.preset!r} are not kept (the collapse "
                                     "scenarios and their N control are)")
            return
        if self.stop_at is None:
            self.experiment_error = "a kept run needs a stop tick (--stop-at)"
            return
        try:
            self.experiment = ExperimentRecorder(
                self._experiment_dir, self.eco, self.monitor, self.preset, self._seed,
                self.stop_at, self._mode(),
                zones=self.zones, tracer=self.tracer, faults=self.faults)
        except Exception as exc:
            self.experiment = None
            self.experiment_error = f"{type(exc).__name__}: {exc}"

    def _end_experiment(self, status: str, reason: str) -> None:
        """Close the current run's experiment, if any, with its final status."""
        recorder = self.experiment
        if recorder is None:
            return
        try:
            if not recorder.finished:
                recorder.finish(status, reason)
            self.last_experiment = recorder.state()
        except Exception as exc:
            self.experiment_error = f"{type(exc).__name__}: {exc}"
        self.experiment = None

    def experiment_status(self) -> Dict[str, Any]:
        """For `/summary`: whether runs are kept, where, the current one and the last one."""
        recorder = self.experiment
        current = None
        if recorder is not None:
            try:
                current = recorder.state()
            except Exception:
                current = None
        return {"enabled": bool(self._experiment_dir),
                "root": str(self._experiment_dir) if self._experiment_dir else None,
                "stop_at": self.stop_at, "mode": self._mode(),
                "current": current, "last": self.last_experiment,
                "error": self.experiment_error}

    def zone_rows(self, after: int = -1, limit: int = 5000) -> List[Dict[str, Any]]:
        zones = self.zones
        return zones.since(after, limit) if zones is not None else []

    def decision_traces(self, limit: int = 50, eligible_only: bool = True,
                        after_tick: int = -1) -> Dict[str, Any]:
        tracer = self.tracer
        if tracer is None:
            return {"traces": [], "summary": None}
        fault = None
        if _is_collapse(self.preset):
            scn = getattr(self.faults, "scenario", None)
            if scn is None:
                from ..stress import collapse_scenarios as spec

                scn = spec.scenario(self.preset)
            fault = int(scn.start)
        elif _is_onoff(self.preset):
            fault = int(_onoff_spec(self.preset).ATTACK_START)
        elif _is_dk_like(self.preset):
            fault = int(_scenario_spec(self.preset).TRIGGER)
        return {"traces": tracer.traces(limit, eligible_only=eligible_only,
                                        after_tick=after_tick),
                "summary": tracer.summary(fault_tick=fault)}

    # ------------------------------------------------------------- the thread
    def enable_auto_response(self, **options: Any) -> Any:
        """
        Attach the optional MAPE-K auto-response
        (`adaptation.AutoResponder`), which acts on DK-RMM's readings through
        the supervisor's standing orders and the experts' rules. Off by
        default; returns the responder.
        """
        from ..adaptation import AutoResponder
        self.responder = AutoResponder(self, **options)
        return self.responder

    def _tick(self, stop: Optional[threading.Event] = None) -> bool:
        """
        One tick under the lock: the step, the monitor (and its recorder),
        the published frame.
        False, and no tick, if `stop` was set while waiting for the lock.
        """
        with self._lock:
            if stop is not None and stop.is_set():
                return False
            if self.reached_stop():
                return False
            if self.faults is not None:
                # The C2-NEAR schedule, as the study's driver applies it: the
                # faults of the coming tick, before that tick is stepped.
                self.faults.before_tick(self.eco.world.tick + 1)
            self.eco.step()
            if self.monitor is not None:
                try:
                    self.monitor.tick()
                except Exception:
                    pass  # the observer is never the reason the observed stops
                if self.responder is not None:
                    try:
                        self.responder.step()
                    except Exception:
                        pass  # the responder never stops the facility either
                if self.recorder is not None:
                    try:
                        with self._record_lock:
                            self.recorder.update(self.monitor, self.eco)
                    except Exception as exc:  # nor is its recorder
                        self.record_error = f"{type(exc).__name__}: {exc}"
            if self.operation is not None:
                try:
                    self.operation.tick()
                except Exception:
                    pass  # an observer never stops the observed
            self._observe_tick()
            if self.reached_stop():
                # The run's last tick: stop here, under this lock, so no
                # further tick is stepped and the experiment is closed whole.
                if stop is not None:
                    stop.set()
                self._stop.set()
                # "run complete" at a scenario's own horizon: the words the
                # Phase 7 harness stopped its runs with, so a live run's event
                # stream ends as the frozen run's does.
                self._stop_reason = (f"reached the stop tick {self.stop_at}" if self.stop_at is not None
                                     else "run complete")
                self.stopping = True
                self._finish_stop()
            self._publish()
            frame = self.last_frame
        self._broadcast({"type": "tick", **frame["snapshot"]})
        return True

    def _watch(self, stop: threading.Event) -> None:
        """
        Tick until told to stop: lock, step, monitor, publish, unlock, sleep.

        The sleep is to the next tick's due time, `tick_seconds` after the last
        one was due, so a slow tick is not followed by a
        further pause and the pace holds on average where `time.sleep` is
        coarse. A loop that falls a tick or more behind starts its schedule
        again rather than racing to catch up. The flag is passed in, so this
        loop answers to the event it was started with and to no later one.
        """
        due = time.monotonic()
        while not stop.is_set():
            try:
                ticked = self._tick(stop)
            except Exception as exc:
                # The run itself failed: kept as failed, then raised as before.
                self._end_experiment("failed", f"{type(exc).__name__}: {exc}")
                raise
            if not ticked:  # stopped while waiting for the lock
                break
            interval = self.tick_seconds
            if interval <= 0.0:
                continue
            due += interval
            wait = due - time.monotonic()
            if wait > 0.0:
                stop.wait(wait)
            elif wait < -interval:
                due = time.monotonic()
        # A stop requested while a tick was in progress is completed here, by
        # the thread that held the lock, so the request could answer at once.
        if self.stopping and stop is self._stop:
            with self._lock:
                self._finish_stop()

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        with self._lock:
            self._end_experiment("incomplete", f"server closed at tick {self.eco.world.tick}")
            self._stop_observers()
            self._stop_monitor()
            self.eco.close()
