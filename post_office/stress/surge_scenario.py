"""
F-S-SURGE: a late trailer, then overload and a capacity cut held to the end,
made for DK-RMM v2's dragon-king test and for a run the facility does not
survive.

    F-S-SURGE   exact Normal to tick 409. At 410, all at once:
                - a trailer of 40 parcels is handed to the intake dock in that
                  one tick: 20 URGENT parcels for HRADEC first, then 20
                  addressed as ordinary post; whatever the dock cannot hold is
                  turned away;
                - arrivals become one every 15 ticks on average (Normal: 40);
                - the batteries of three robots (R1, R2, R3) fail: each is set
                  flat where it stands;
                - every charge point is removed (the rescue crew stays).
                From then on another trailer like the first every 200 ticks
                (610, 810, ...), and nothing is put back.

Version history (`docs/surge-scenario.md`): the trailer alone at 2047, then
alone at 410; the overload and the capacity cut were added on request
(2026-10-27) because a one-off trailer leaves the facility working.

What it does, in DK-RMM v2's terms (`docs/dkrmm-v2-design.md`):

- **flow** (`flow_imbalance`): the trailers and the faster arrivals put more
  work on the floor than leaves it (`backlog_level`, task waits).
- **service** (`service_loss`): the dock turns the overflow away
  (`dock_refusals`) and urgent parcels pass their promised departure
  (`overdue_parcels`, `overdue_urgent_parcels`).
- **resources**: the dock is full (`dock_fill`), the charge points are gone,
  and three robots are flat at once (`fleet_degradation`), with the rest
  following as their batteries run down.

**Why 410.** Early, on request, and the earliest tick that held up when the
trailer was the only fault: an earlier dragon-king test (a rank test, since
replaced by `dkrmm/criticality.py`) read the last 80 severity readings, and this early there are only
about 20, including the shift's opening. DK-RMM reads at ticks 1, 21, 41, ...;
everything lands 11 ticks before the reading at 421.

**How it is applied.** From outside the ecosystem, by `SurgeFaults` at
`START`. The arrival rate is `generator.mean_interval` (the knob C2-NEAR C0
uses); the charge points are `env.stations`, popped as C-S-STARVE pops them;
a failed battery is `robot.battery_level = 0`, after which the robot's own
step reports `battery_empty` and asks for the rescue crew. The trailers go
through the seams the generator itself uses: `generator._free_dock_cell`
and `generator.max_on_dock` decide whether a parcel fits, `env.add_parcel`
puts it on the dock (which logs `parcel_arrived`), and a parcel that does not
fit is logged as `arrival_refused` exactly as the generator logs one. The
trailer is unloaded before the step of 410, so the floor's own
`parcel_arrived` events for it carry tick 409 (the clock has not advanced
yet), while the parcels are stamped as arrived at 410. The generator's two
random streams are not drawn from, so Normal's own arrivals
after 410 arrive at the same ticks as in N (their ids, and so their
addresses, follow the trailer's). Nothing in `post_office/communication`,
`simulation`, `agents`, `dkrmm`, `environment` or `policy` changes.

There is no removal or undo path: no charge point is put back, no battery
restored by this module, the arrival rate is never reset, and each trailer's
parcels are the facility's from then on.

The activation is in the event log as `stress_fault_activated` (an
experiment annotation DK-RMM never sees), with the accepted and refused ids.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Tuple

from ..agents.subagents.sorting_subagents import POSTCODES, make_address
from ..communication.events import EventCategory
from ..config.settings import SCENARIO_META, SURGE_PRESETS, normal_config
from ..environment.parcels import Parcel, ParcelSize
from ..environment.zones import Zone

# ------------------------------------------------------------------ identity
STUDY = "SURGE-SCENARIO"
LABEL = "Surge and capacity cut"
#: Results live here and nowhere else.
RESULTS_DIR = "results/surge_scenario"

# ------------------------------------------------------------------- the run
#: The tick the trailer is unloaded.
START = 410
RUN_TICKS = 2800
SEEDS: Tuple[int, ...] = (11, 12, 13, 14, 15)

# --------------------------------------------------------------- the trailer
#: The URGENT part: unloaded first, all for one route.
TRAILER_URGENT = 20
TRAILER_ROUTE = "HRADEC"
#: The rest, addressed as the generator addresses a parcel (`make_address`,
#: deterministic per parcel id and seed), unloaded after the urgent part.
TRAILER_ORDINARY = 20
TRAILER_TOTAL = TRAILER_URGENT + TRAILER_ORDINARY
#: Every trailer parcel is SMALL (one size unit), so van capacity is never
#: what decides whether an urgent parcel makes its van.
TRAILER_SIZE = ParcelSize.SMALL

#: Another trailer like the first every this many ticks after `START`.
TRAILER_EVERY = 200

# ------------------------------------------------------- overload and the cut
#: Mean ticks between ordinary arrivals from `START` on (Normal: 40).
SURGE_INTERVAL = 15.0
#: Robots whose battery fails at `START`, the first of the fleet by id.
FAILED_ROBOTS = 3
#: Every charge point is removed at `START`; the rescue crew is kept.

#: Mechanism name, as `stress_fault_activated` records it.
TRAILER_SURGE = "trailer_surge"


# ---------------------------------------------------------------- scenarios
@dataclass(frozen=True)
class Scenario:
    """The scenario: the same shape as `collapse_scenarios.Scenario`, which the runner's strip reads."""

    id: str
    preset: str
    label: str
    mechanism: str
    expected: str
    start: Optional[int]
    holds_until: str

    @property
    def control(self) -> bool:
        return self.start is None

    @property
    def fault_id(self) -> str:
        return self.id

    @property
    def mechanism_name(self) -> str:
        return "" if self.control else TRAILER_SURGE

    @property
    def short_label(self) -> str:
        _, sep, rest = self.label.partition(" · ")
        return rest if sep else self.label

    def as_dict(self) -> Dict[str, Any]:
        return {**asdict(self), "control": self.control,
                "fault_id": self.fault_id, "mechanism_name": self.mechanism_name}


def _from_settings(preset: str) -> Scenario:
    """The scenario from the registry's wording (`settings.SCENARIO_META`), so the page and this module agree."""
    meta = SCENARIO_META[preset]
    return Scenario(id=SURGE_PRESETS[preset], preset=preset, label=meta["label"],
                    mechanism=meta["purpose"], expected=meta["about"], start=START,
                    holds_until="end of run; nothing is put back")


SCENARIOS: Dict[str, Scenario] = {sid: _from_settings(p) for p, sid in SURGE_PRESETS.items()}
PRESET_OF: Dict[str, str] = {s.preset: s.id for s in SCENARIOS.values()}


def scenario(key: str) -> Scenario:
    """The scenario named `key`: its id (`FS-SURGE`) or its preset (`fs-surge`); a ValueError otherwise."""
    text = str(key)
    if text in PRESET_OF:
        return SCENARIOS[PRESET_OF[text]]
    if text.upper() in SCENARIOS:
        return SCENARIOS[text.upper()]
    raise ValueError(f"scenario is one of {', '.join(PRESET_OF)}, not {key!r}")


# ------------------------------------------------------------- configuration
def config(scn: Scenario) -> Dict[str, Any]:
    """`normal_config()`: the trailer is applied beside the run, never through the configuration."""
    return normal_config()


def schedule(scn: Scenario) -> List[Dict[str, Any]]:
    """The one row of `scn` (`{tick, mechanism, fault_id, detail}`)."""
    if scn.control:
        return []
    detail = {"holds_until": scn.holds_until, "urgent": TRAILER_URGENT,
              "urgent_route": TRAILER_ROUTE, "ordinary": TRAILER_ORDINARY,
              "size": TRAILER_SIZE.value, "order": "urgent first, then ordinary",
              "trailer_every": TRAILER_EVERY, "arrival_interval": SURGE_INTERVAL,
              "failed_robots": FAILED_ROBOTS, "charge_points": "all removed",
              "rescue": "facility"}
    return [{"tick": int(scn.start), "mechanism": TRAILER_SURGE,
             "fault_id": scn.fault_id, "detail": detail}]


def definition(scn: Scenario) -> Dict[str, Any]:
    """Everything a run of `scn` is defined by, as one JSON-able dictionary."""
    return {"study": STUDY, "label": LABEL, "scenario": scn.as_dict(),
            "run_ticks": RUN_TICKS, "seeds": list(SEEDS), "start": START,
            "schedule": schedule(scn), "config": config(scn)}


def fingerprint(scn: Scenario) -> str:
    """sha256 over the canonical JSON of `definition(scn)`."""
    text = json.dumps(definition(scn), sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --------------------------------------------------------------- the trailer
def urgent_address(route: str = TRAILER_ROUTE) -> str:
    """What an urgent trailer parcel says, in the form the sorting sub-agents read."""
    return f"{route.title()} {POSTCODES[route]}, urgent"


class Trailer:
    """
    Unloads the trailer onto the dock in one tick, as the generator would put
    each parcel there: a free intake cell and room under `max_on_dock`, or
    `arrival_refused`. Never draws from the generator's random streams.
    """

    def __init__(self, eco: Any) -> None:
        self.eco = eco
        self.accepted: List[str] = []
        self.urgent: List[str] = []
        self.refused = 0
        self.unloaded_at: Optional[int] = None
        #: Each urgent parcel's promised departure, noted while it is inside,
        #: so its lateness can still be judged once it has left the building.
        self.promises: Dict[str, int] = {}
        #: Trailers unloaded so far.
        self.trailers = 0

    def _offer(self, tick: int, urgent: bool) -> Optional[Parcel]:
        gen = self.eco.generator
        cell = gen._free_dock_cell()
        on_dock = len(gen.env.parcels_in(Zone.INTAKE))
        if cell is None or on_dock >= gen.max_on_dock:
            gen.refused += 1
            self.refused += 1
            gen.logger.emit(EventCategory.PARCEL, "arrival_refused", tick=tick,
                            actor="INTAKE_DOCK", reason="dock full", on_dock=on_dock,
                            refused_total=gen.refused)
            return None
        parcel_id = gen.ids.next("P")
        address = urgent_address() if urgent else make_address(parcel_id, self.eco.seed)
        parcel = Parcel(parcel_id=parcel_id, origin=Zone.INTAKE, size=TRAILER_SIZE,
                        address=address)
        parcel.stamp("arrived", tick)
        parcel.record(tick, "INTAKE_DOCK", "arrived", cell=cell.as_dict())
        gen.env.add_parcel(parcel, at=cell)
        gen.created += 1
        self.accepted.append(parcel_id)
        if urgent:
            self.urgent.append(parcel_id)
        return parcel

    def unload(self, tick: int) -> Dict[str, Any]:
        """One trailer, urgent first; returns what happened to it, for its activation event."""
        gen = self.eco.generator
        on_dock_before = len(gen.env.parcels_in(Zone.INTAKE))
        accepted0, urgent0, refused0 = len(self.accepted), len(self.urgent), self.refused
        for _ in range(TRAILER_URGENT):
            self._offer(tick, urgent=True)
        for _ in range(TRAILER_ORDINARY):
            self._offer(tick, urgent=False)
        self.unloaded_at = int(tick)
        self.trailers += 1
        return {"offered": TRAILER_TOTAL, "accepted": len(self.accepted) - accepted0,
                "accepted_urgent": len(self.urgent) - urgent0,
                "refused_at_dock": self.refused - refused0,
                "on_dock_before": on_dock_before,
                "on_dock_after": len(gen.env.parcels_in(Zone.INTAKE)),
                "max_on_dock": int(gen.max_on_dock),
                "accepted_ids": list(self.accepted[accepted0:]),
                "urgent_ids": list(self.urgent[urgent0:])}

    def urgent_state(self) -> Dict[str, int]:
        """The urgent parcels now: still inside, past their promise unbagged, gone, gone late."""
        env, tick = self.eco.env, int(self.eco.world.tick)
        inside = overdue = 0
        for pid in self.urgent:
            parcel = env.parcels.get(pid)
            if parcel is None:
                continue
            inside += 1
            due = parcel.due_by
            if (due is not None and tick > int(due)
                    and not (getattr(parcel, "bagged_in", "") or getattr(parcel, "loaded_on", ""))):
                overdue += 1
        late = 0
        for van in env.departures.gone():
            for pid in van.loaded:
                due = self.promises.get(pid)
                if due is not None and int(van.departed_at) > due:
                    late += 1
        return {"urgent_inside": inside, "urgent_overdue_now": overdue,
                "urgent_dispatched": len(self.urgent) - inside, "urgent_dispatched_late": late}

    def remember_promises(self) -> None:
        """Note the promise of each urgent parcel still inside. Reads only."""
        for pid in self.urgent:
            parcel = self.eco.env.parcels.get(pid)
            if parcel is not None and parcel.due_by is not None:
                self.promises[pid] = int(parcel.due_by)


# --------------------------------------------------------------- the faults
class SurgeFaults:
    """
    The scenario's one scheduled fault, applied as its tick comes: the shape
    of `collapse_scenarios.CollapseFaults` (`before_tick`, `faults_applied`,
    `status`, `scenario`, `schedule`, `applied`), so the runner carries it the
    same way. Nothing removes, restores or reverts.
    """

    def __init__(self, eco: Any, scn: Scenario) -> None:
        self.eco = eco
        self.scenario = scn
        self.schedule: List[Dict[str, Any]] = list(schedule(scn))
        self.applied: Dict[str, Dict[str, Any]] = {}
        self.trailer = Trailer(eco)
        #: The robots whose battery failed and the charge points removed, at `START`.
        self.failed_robots: List[str] = []
        self.stations_removed: List[str] = []

    def before_tick(self, tick: int) -> List[str]:
        """Fire the row due at `tick`, once. Called before `eco.step()`."""
        if self.trailer.urgent:
            self.trailer.remember_promises()
        fired: List[str] = []
        for row in self.schedule:
            if int(row["tick"]) != int(tick) or row["fault_id"] in self.applied:
                continue
            if row["mechanism"] != TRAILER_SURGE:
                raise ValueError(f"unknown scenario mechanism {row['mechanism']!r}")
            detail = {**row["detail"], **self.trailer.unload(int(tick)),
                      **self._overload_and_cut(int(tick))}
            self.applied[row["fault_id"]] = {"tick": int(tick), "mechanism": TRAILER_SURGE, **detail}
            self.eco.logger.emit(
                EventCategory.SIMULATION, "stress_fault_activated", tick=int(tick),
                actor="SIMULATION", mechanism=TRAILER_SURGE, fault_id=row["fault_id"],
                study=STUDY, scenario=self.scenario.id, **detail)
            fired.append(row["fault_id"])
        start = self.scenario.start
        if (start is not None and self.scenario.fault_id in self.applied
                and int(tick) > int(start) and (int(tick) - int(start)) % TRAILER_EVERY == 0):
            number = self.trailer.trailers + 1
            detail = self.trailer.unload(int(tick))
            self.eco.logger.emit(
                EventCategory.SIMULATION, "stress_fault_activated", tick=int(tick),
                actor="SIMULATION", mechanism="trailer", fault_id=f"{self.scenario.fault_id}-T{number}",
                study=STUDY, scenario=self.scenario.id, trailer=number, **detail)
        return fired

    def _overload_and_cut(self, tick: int) -> Dict[str, Any]:
        """The faster arrivals, the failed batteries and the removed charge points, at `START`."""
        eco = self.eco
        before = float(eco.generator.mean_interval)
        eco.generator.mean_interval = float(SURGE_INTERVAL)
        failed = []
        for robot in eco.fleet.all()[:FAILED_ROBOTS]:
            robot.battery_level = 0.0
            failed.append(robot.robot_id)
        self.failed_robots = failed
        removed: Dict[str, Optional[str]] = {}
        for station_id in sorted(eco.env.stations):
            station = eco.env.stations.pop(station_id, None)
            if station is not None:
                removed[station_id] = station.occupant
        self.stations_removed = sorted(removed)
        return {"arrival_interval_before": before, "arrival_interval_after": float(SURGE_INTERVAL),
                "batteries_failed": failed, "stations_removed": sorted(removed),
                "occupied_at_removal": removed, "stations_after": sorted(eco.env.stations)}

    def faults_applied(self) -> List[Dict[str, Any]]:
        return [{"fault_id": fault_id, **detail} for fault_id, detail in self.applied.items()]

    def status(self) -> Dict[str, Any]:
        """Where the scenario stands, for the live page and the driver. Plain values, no lock needed."""
        eco = self.eco
        applied = self.applied.get(self.scenario.fault_id)
        trailer = self.trailer
        try:
            urgent = trailer.urgent_state()
        except Exception:
            urgent = {}
        return {
            "scenario": self.scenario.id, "preset": self.scenario.preset,
            "label": self.scenario.label, "mechanism": self.scenario.mechanism_name,
            "start": self.scenario.start,
            "applied_at": int(applied["tick"]) if applied else None,
            "trailers": int(trailer.trailers),
            "offered": TRAILER_TOTAL * int(trailer.trailers),
            "batteries_failed": list(self.failed_robots),
            "stations_removed": list(self.stations_removed),
            "arrival_interval": float(eco.generator.mean_interval),
            "accepted": len(trailer.accepted), "refused_at_dock": int(trailer.refused),
            **urgent,
            # The collapse strip's counters, none of which this scenario has.
            "rule_installed": False, "dropped": 0, "dropped_by_direction": {}, "delayed": 0,
            "delay_ticks": None, "held": 0, "release_at": None, "passed": 0, "held_now": 0,
            "recovery_refused": 0, "rescue_crew": "facility",
            "stations": sorted(eco.env.stations),
        }


__all__ = [
    "LABEL", "PRESET_OF", "RESULTS_DIR", "RUN_TICKS", "SCENARIOS", "SEEDS", "START", "STUDY",
    "Scenario", "SurgeFaults", "TRAILER_ORDINARY", "TRAILER_ROUTE", "TRAILER_SIZE",
    "TRAILER_SURGE", "TRAILER_TOTAL", "TRAILER_URGENT", "TRAILER_EVERY", "SURGE_INTERVAL",
    "FAILED_ROBOTS", "Trailer", "config", "definition",
    "fingerprint", "schedule", "scenario", "urgent_address",
]
