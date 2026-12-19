"""The MAPE-K responder (see the package docstring)."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from ..communication.events import EventCategory

#: Plan: evidence kind -> mitigation. Each mitigation is applied at most once
#: per episode (from the first triggering reading to the restore), so the
#: response cannot oscillate.
PLAN: Dict[str, str] = {
    "energy_depletion": "charge_earlier",
    "fleet_degradation": "fewer_transports",
    "allocation_failure": "fewer_transports",
    "futile_coordination": "fewer_transports",
    "capacity_exhaustion": "bypass_storage",
}

#: What each policy mitigation sets, from the policy as it was (the value
#: restored afterwards).
CHARGE_EARLIER_RESERVE = 50.0     # reserve battery: charge from 50% instead of 35%
FEWER_TRANSPORTS_STEP = 2         # concurrent transports down by two ...
FEWER_TRANSPORTS_MIN = 3          # ... never below three
ESCALATED = ("UNSTABLE", "RCT")


class AutoResponder:
    """
    `source`: an object with `.eco` and `.monitor` (a SimulationRunner), read
    afresh on each step so a reset is followed. `hold`: STABLE readings in a
    row before the mitigations are undone. `trigger`: "escalated" (UNSTABLE or
    RCT, or the early warning) or "warning" (the early warning only).
    """

    def __init__(self, source: Any, hold: int = 10, trigger: str = "escalated",
                 plan: Optional[Dict[str, str]] = None) -> None:
        self.source = source
        self.hold = int(hold)
        self.trigger = trigger
        self.plan = dict(plan or PLAN)
        self.active: Dict[str, Dict[str, Any]] = {}
        self.actions: List[Dict[str, Any]] = []
        self._seen = -1
        self._stable_run = 0

    # ------------------------------------------------------------ helpers
    @property
    def eco(self) -> Any:
        return getattr(self.source, "eco", None)

    @property
    def monitor(self) -> Any:
        return getattr(self.source, "monitor", None)

    def _emit(self, what: str, **fields: Any) -> None:
        eco = self.eco
        try:
            eco.logger.emit(EventCategory.SUPERVISOR, "auto_response",
                            tick=int(eco.world.tick), actor="AUTO-RESPONDER", action=what, **fields)
        except Exception:
            pass

    def _triggered(self, a: Any) -> bool:
        warning = bool((getattr(a, "dk", None) or {}).get("csd"))
        if self.trigger == "warning":
            return warning
        state = getattr(getattr(a, "state", None), "value", str(getattr(a, "state", "")))
        return state in ESCALATED or warning or bool(getattr(a, "zone_alarms", None))

    # --------------------------------------------------------- mitigations
    def _apply(self, action: str, a: Any) -> Optional[Dict[str, Any]]:
        eco = self.eco
        sup = getattr(eco, "supervisor", None)
        pol = eco.world.policy
        if action == "charge_earlier":
            before = float(pol.reserve_battery)
            if before >= CHARGE_EARLIER_RESERVE:
                return None
            sup.set_policy(note="auto-response: charge earlier (energy depletion)",
                           reserve_battery=CHARGE_EARLIER_RESERVE)
            return {"field": "reserve_battery", "before": before}
        if action == "fewer_transports":
            before = int(pol.max_concurrent_transports)
            after = max(FEWER_TRANSPORTS_MIN, before - FEWER_TRANSPORTS_STEP)
            if after >= before:
                return None
            sup.set_policy(note="auto-response: fewer concurrent transports (fleet trouble)",
                           max_concurrent_transports=after)
            return {"field": "max_concurrent_transports", "before": before}
        if action == "bypass_storage":
            before = bool(pol.store_normal_parcels)
            if not before:
                return None
            sup.set_policy(note="auto-response: normal parcels bypass storage (capacity)",
                           store_normal_parcels=False)
            return {"field": "store_normal_parcels", "before": before}
        return None

    def _undo(self, action: str, record: Dict[str, Any]) -> None:
        eco = self.eco
        field = record.get("field")
        if field:
            eco.supervisor.set_policy(note=f"auto-response: restore {field}",
                                      **{field: record["before"]})

    # ---------------------------------------------------------------- loop
    def step(self) -> Optional[Dict[str, Any]]:
        """Call once per tick after the monitor; acts only on a new reading."""
        mon = self.monitor
        if mon is None or not getattr(mon, "history", None):
            return None
        a = mon.history[-1]
        if a.tick == self._seen:
            return None
        self._seen = a.tick
        state = getattr(a.state, "value", str(a.state))
        done: Dict[str, Any] = {}
        if self._triggered(a):
            self._stable_run = 0
            for kind in list(getattr(a, "kinds", []) or []):
                action = self.plan.get(kind)
                if action is None or action in self.active:
                    continue
                try:
                    record = self._apply(action, a)
                except Exception as exc:  # the responder never stops the facility
                    record = None
                    self._emit("failed", mitigation=action, error=repr(exc))
                if record is not None:
                    self.active[action] = record
                    entry = {"tick": a.tick, "do": action, "because": kind, "state": state}
                    self.actions.append(entry)
                    self._emit("apply", mitigation=action, because=kind, state=state)
                    done[action] = kind
        elif state == "STABLE":
            self._stable_run += 1
            if self.active and self._stable_run >= self.hold:
                for action, record in list(self.active.items()):
                    try:
                        self._undo(action, record)
                    except Exception as exc:
                        self._emit("failed", mitigation=action, error=repr(exc))
                    self.actions.append({"tick": a.tick, "undo": action})
                    self._emit("restore", mitigation=action)
                self.active.clear()
        else:
            self._stable_run = 0
        return done or None

    def status(self) -> Dict[str, Any]:
        return {"hold": self.hold, "trigger": self.trigger, "active": sorted(self.active),
                "actions": list(self.actions)}
