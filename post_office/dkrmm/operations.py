"""
The state snapshot: what the facility looks like at the moment of assessment.

Many of DK-RMM's indicators need to know what the building holds right now,
which no single event says: how many parcels are inside it and where, how many robots can
be given work, whether the charge points are taken, whether the vans are at
their bays, how full the shelves and the dock are, how many messages the bus
is holding back, which parcels are past their promised departure and how
long the oldest ready task has waited. It is read off the ecosystem at
assessment time.

**Read-only, and every read may fail.** This module holds the only place where
DK-RMM looks at the world rather than at the log, so the constraint is stated
here: nothing in it writes to the environment, the fleet, the tasks, the bus
or the agents, nothing emits an event, and every read is wrapped so that an
ecosystem without the attribute (a test's fake, an older build) yields None
for that field rather than an exception or a plausible-looking zero. A
missing read makes the indicator that needed it *not evaluable*, which the
page shows as "n/a". A facility whose dock could not be read is not a
facility with an empty dock.

The snapshot is a plain dict so the assessment can carry it as it is.
"""

from __future__ import annotations

import importlib
from typing import Any, Callable, Dict, List, Optional, Tuple

#: Above this many registered agents the declared-edge set is built from the
#: parent/child links only, rather than by asking the directory about every
#: ordered pair. The facility has 28, so the full set is what is used here;
#: the cap keeps the cost quadratic only while quadratic is cheap.
DECLARED_EDGES_FULL_UP_TO = 40

#: Ticks a ready task may wait before a free robot standing beside it counts
#: as an allocation failure: the scheduler assigns on its own step, so a task
#: made ready a tick or two before the snapshot is not yet a missed one. Six
#: is the reply deadline (`thresholds.REPLY_DEADLINE`), the time any request
#: in the facility is given.
ALLOCATION_GRACE = 6

#: The facility's experts, whose presence `experts` reports (the same tuple as
#: `indicators.EXPERTS`, repeated so that neither module imports the other).
EXPERTS: Tuple[str, ...] = ("PLANNER", "INTAKE", "SORTING", "SCHEDULING",
                            "ROUTING", "RESOURCE", "DISPATCH")


def _read(errors: Dict[str, str], name: str, reader: Callable[[], Any]) -> Any:
    """One guarded read. None, and a note in `errors`, when it is unavailable."""
    try:
        return reader()
    except Exception as exc:  # any failure at all: the field is unreadable
        errors[name] = f"{type(exc).__name__}: {exc}"
        return None


def _ratio(numerator: Optional[float], denominator: Optional[float],
           cap: Optional[float] = None) -> Optional[float]:
    if numerator is None or denominator is None or denominator <= 0:
        return None
    value = float(numerator) / float(denominator)
    if cap is not None:
        value = min(cap, value)
    return max(0.0, value)


def declared_edges(directory: Any) -> Optional[List[Tuple[str, str]]]:
    """
    The declared structure as ordered (sender, receiver) pairs, from the
    agent directory: every parent/child link both ways, plus (while the
    roster is at most DECLARED_EDGES_FULL_UP_TO agents) every pair the
    directory's own `may_send` allows. `may_send` is a pure check with no
    side effect, so asking it is a read. None when the directory cannot be
    read at all.
    """
    try:
        records = list(directory.all())
    except Exception:
        return None
    edges = set()
    for record in records:
        parent = getattr(record, "parent_id", None)
        child = getattr(record, "agent_id", None)
        if parent and child:
            edges.add((str(parent), str(child)))
            edges.add((str(child), str(parent)))
    if len(records) <= DECLARED_EDGES_FULL_UP_TO and hasattr(directory, "may_send"):
        ids = [str(getattr(r, "agent_id", "")) for r in records]
        for a in ids:
            for b in ids:
                if a == b:
                    continue
                try:
                    allowed = directory.may_send(a, b)[0]
                except Exception:
                    allowed = False
                if allowed:
                    edges.add((a, b))
    return sorted(edges)


# ------------------------------------------------------------------ energy
def energy_model(eco: Any) -> Optional[Dict[str, float]]:
    """
    The facility's own energy costs, read from the running objects rather than
    imported: battery points per cell moved and per pick or drop
    (`robots/robot.py`: MOVE_COST, HANDLING_COST), and the congestion factor
    SUB-BATTERY's honest estimate multiplies a planned route by (real journeys
    are longer than the empty-floor distance). None when they cannot be read.
    """
    try:
        robots = list(eco.fleet.all())
        if not robots:
            return None
        # Through the class's ancestry: a scenario may run the fleet as a
        # subclass defined elsewhere (the keep-working setting does), and the
        # costs are the robot module's, not the subclass's (fixed 2026-10-29:
        # before, the three energy indicators were never evaluable there).
        for cls in type(robots[0]).__mro__:
            module = importlib.import_module(cls.__module__)
            if hasattr(module, "MOVE_COST") and hasattr(module, "HANDLING_COST"):
                move, handling = float(module.MOVE_COST), float(module.HANDLING_COST)
                break
        else:
            return None
    except Exception:
        return None
    try:
        congestion = float(eco.agents["SUB-BATTERY"].CONGESTION)
    except Exception:
        congestion = 1.0
    return {"move": move, "handling": handling, "congestion": congestion,
            "per_cell": move * congestion}


def nearest_station(env: Any, at: Any, free_only: bool = False,
                    holder: str = "") -> Optional[int]:
    """Cells from `at` to the nearest charge point (free ones, or held by `holder`)."""
    best: Optional[int] = None
    for station in getattr(env, "stations", {}).values():
        if free_only and getattr(station, "occupant", None) not in (None, holder or None):
            continue
        d = env.distance(at, station.position)
        if d is not None and (best is None or d < best):
            best = d
    return best


def errand_need(eco: Any, model: Dict[str, float], robot: Any, pickup: Any,
                dropoff: Any, picked: bool = False) -> Optional[float]:
    """
    Battery points a transport errand needs by the facility's own cost model:
    the walk still to do (to the pickup, if not yet picked, then to the drop)
    and the handling left, plus the walk from the drop to the nearest charge
    point, so the robot ends the errand able to reach one. None when a leg has
    no path.
    """
    env = eco.env
    at = robot.current_position
    if picked:
        legs = [env.distance(at, dropoff)]
        handling = model["handling"]
    else:
        legs = [env.distance(at, pickup), env.distance(pickup, dropoff)]
        handling = 2 * model["handling"]
    back = nearest_station(env, dropoff)
    if any(leg is None for leg in legs) or back is None:
        return None
    return (sum(legs) + back) * model["per_cell"] + handling


def snapshot_state(eco: Any) -> Dict[str, Any]:
    """
    Read the facility's present condition. Reads only; never raises.

    Fields (each None when the read failed, with the reason in `errors`):

    - `backlog`: parcels inside the building (`len(eco.env.parcels)`).
    - `by_zone`: those parcels counted by `parcel.current_zone`, with the
      ones on a robot (position None) under "carried". Each parcel once.
    - `unfinished_tasks`: tasks not COMPLETED, FAILED or CANCELLED.
    - `refused_total`: arrivals the dock has turned away so far.
    - `held_now`: messages the bus is holding back right now.
    - `resources`: per category (robots, charge_points, routes, storage,
      dock) the counts it was read from, its utilisation `value` in [0, 1]
      and whether it is `evaluable`.
    - `resource_saturation`: the maximum over the evaluable categories, the
      bottleneck; None when the roster of robots is empty or unreadable.
    - `declared_edges`: the declared structure, see `declared_edges`.
    - `tick`: the assessment tick (v2).
    - `overdue`: parcels inside past their promised departure and not yet
      bagged or loaded: `count`, `urgent` (priority URGENT), `oldest` (ticks
      past the promise of the longest-overdue one) (v2).
    - `ready_tasks`: tasks unassigned with their dependencies done: `count`
      and `oldest_age` in ticks (v2).
    - `stages`: the parcels standing at each stage of the line, as
      {parcel_id: tick it entered that status, or None}: `sorting` (booked in,
      not yet classified: REGISTERED), `storage` (STORED) and `dispatch`
      (AWAITING_DISPATCH and not yet in a bag). The monitor ages them (v2).
    - `bagged_past_due`: parcels in a bag, not on a van, whose promised
      departure has passed (v2).
    - `battery`: `low` (robots at or below their own low-battery level) and
      `fleet` (robots in the roster) (v2).
    - `idle_with_work`: `available` robots, `ready` tasks that have waited
      more than ALLOCATION_GRACE ticks, and `value`, the smaller of the two:
      robots that could be working on work left waiting (v2).
    - `experts`: the experts present in the roster (v2).
    - `energy`: by the facility's own cost model (`energy_model`), each robot
      on a transport errand's shortfall against what the rest of it and the
      walk to the nearest charge point need (`shortfall`, the largest;
      `by_robot`), the robots needing charge that cannot reach a free point
      (`unreachable`), and the fleet's mean battery (2026-10-29).
    """
    errors: Dict[str, str] = {}
    out: Dict[str, Any] = {"errors": errors}

    env = _read(errors, "env", lambda: eco.env)
    fleet = _read(errors, "fleet", lambda: eco.fleet)

    # ---------------------------------------------------------- parcels
    parcels = _read(errors, "parcels", lambda: list(env.parcels.values()))
    out["backlog"] = len(parcels) if parcels is not None else None
    by_zone: Optional[Dict[str, int]] = None
    if parcels is not None:
        def count_zones() -> Dict[str, int]:
            zones: Dict[str, int] = {}
            for parcel in parcels:
                if getattr(parcel, "position", None) is None:
                    key = "carried"
                else:
                    zone = getattr(parcel, "current_zone", None)
                    key = str(getattr(zone, "value", zone) or "unknown")
                zones[key] = zones.get(key, 0) + 1
            return zones
        by_zone = _read(errors, "by_zone", count_zones)
    out["by_zone"] = by_zone

    def unfinished() -> int:
        counts = eco.world.tasks.counts()
        return sum(int(n) for status, n in counts.items()
                   if status not in ("COMPLETED", "FAILED", "CANCELLED"))
    out["unfinished_tasks"] = _read(errors, "unfinished_tasks", unfinished)
    out["refused_total"] = _read(errors, "refused_total",
                                 lambda: int(eco.generator.refused))
    out["held_now"] = _read(errors, "held_now", lambda: len(eco.bus._held))

    # -------------------------------------------------------- resources
    resources: Dict[str, Dict[str, Any]] = {}

    # Robots: the fleet's own `is_available` (via `fleet.available()`) says
    # which can be given work; the rest are busy, charging, flat or stuck.
    roster = _read(errors, "robots.roster", lambda: len(fleet))
    available = _read(errors, "robots.available", lambda: len(fleet.available()))
    robots_value = None
    if roster is not None and available is not None and roster > 0:
        robots_value = max(0.0, min(1.0, 1.0 - available / roster))
    resources["robots"] = {"roster": roster, "available": available,
                           "value": robots_value,
                           "evaluable": robots_value is not None}

    # Charge points: occupied over existing. With no points at all the
    # answer depends on whether anybody needs one: 1.0 if so, 0.0 if not.
    points = _read(errors, "charge.points", lambda: len(env.stations))
    occupied = _read(errors, "charge.occupied", lambda: sum(
        1 for s in env.stations.values() if getattr(s, "occupant", None) is not None))
    needing = _read(errors, "charge.needing", lambda: len(fleet.needing_charge()))
    charge_value = None
    if points is not None and occupied is not None:
        if points > 0:
            charge_value = max(0.0, min(1.0, occupied / points))
        elif needing is not None:
            charge_value = 1.0 if needing > 0 else 0.0
    resources["charge_points"] = {"points": points, "occupied": occupied,
                                  "needing": needing, "value": charge_value,
                                  "evaluable": charge_value is not None}

    # Routes: declared routes with no van at the bay. Before `start()` the
    # bay is empty and every route reads closed; with no routes declared the
    # fraction is 0.0 by convention and not evaluable.
    declared = _read(errors, "routes.declared", lambda: len(env.departures.routes))
    open_routes = _read(errors, "routes.open", lambda: sum(
        1 for route in env.departures.routes
        if env.departures._bay.get(route) is not None))
    routes_value = None
    routes_ok = False
    if declared is not None and open_routes is not None:
        if declared > 0:
            routes_value = max(0.0, min(1.0, (declared - open_routes) / declared))
            routes_ok = True
        else:
            routes_value = 0.0
    resources["routes"] = {"declared": declared, "open": open_routes,
                           "value": routes_value, "evaluable": routes_ok}

    # Storage: shelves used over shelves there are.
    used = _read(errors, "storage.used", lambda: int(env.storage.used))
    capacity = _read(errors, "storage.capacity", lambda: int(env.storage.capacity))
    storage_value = _ratio(used, capacity, cap=1.0)
    resources["storage"] = {"used": used, "capacity": capacity,
                            "value": storage_value,
                            "evaluable": storage_value is not None}

    # Dock: parcels on the intake dock over the cap the generator refuses
    # at. "On the dock" is the generator's own reading, `parcels_in(INTAKE)`:
    # a parcel with a position whose current zone is INTAKE, which is what
    # `by_zone["INTAKE"]` counted above (carried parcels are under "carried").
    on_dock = by_zone.get("INTAKE", 0) if by_zone is not None else None
    max_on_dock = _read(errors, "dock.max_on_dock",
                        lambda: int(eco.generator.max_on_dock))
    dock_value = _ratio(on_dock, max_on_dock, cap=1.0)
    resources["dock"] = {"on_dock": on_dock, "max_on_dock": max_on_dock,
                         "value": dock_value,
                         "evaluable": dock_value is not None}

    out["resources"] = resources
    # The bottleneck: the tightest category. Evaluable only when there are
    # robots to speak of, as the design says; a facility with no fleet has
    # no resource picture worth a number.
    if roster is not None and roster > 0:
        values = [c["value"] for c in resources.values()
                  if c["evaluable"] and c["value"] is not None]
        out["resource_saturation"] = max(values) if values else None
    else:
        out["resource_saturation"] = None

    # ----------------------------------------------- service and queue (v2)
    # Read for DK-RMM v2's service and flow indicators. A parcel is overdue
    # when the departure promised at the intake gate (`due_by`) has passed and
    # it has not been bagged or loaded: once in a bag it waits for the
    # timetable, not for the facility (the operation watch's definition,
    # `observability/operation.py::_work`, read here rather than imported so
    # that this package depends on nothing above it).
    now = _read(errors, "tick", lambda: int(eco.world.tick))
    out["tick"] = now

    def overdue() -> Dict[str, int]:
        count = urgent = oldest = 0
        for parcel in parcels or []:
            due = getattr(parcel, "due_by", None)
            if due is None or now <= int(due):
                continue
            if getattr(parcel, "bagged_in", "") or getattr(parcel, "loaded_on", ""):
                continue
            count += 1
            oldest = max(oldest, now - int(due))
            prio = getattr(parcel, "priority", None)
            if str(getattr(prio, "value", prio) or "").upper() == "URGENT":
                urgent += 1
        return {"count": count, "urgent": urgent, "oldest": oldest}
    out["overdue"] = (_read(errors, "overdue", overdue)
                      if parcels is not None and now is not None else None)

    def ready_tasks() -> Dict[str, int]:
        ready = list(eco.world.tasks.ready())
        ages = [now - int(getattr(t, "created_tick", now) or now) for t in ready]
        return {"count": len(ready), "oldest_age": max(ages) if ages else 0,
                "waiting": sum(1 for age in ages if age > ALLOCATION_GRACE)}
    out["ready_tasks"] = (_read(errors, "ready_tasks", ready_tasks)
                          if now is not None else None)

    # ------------------------------------------- stages of the line (v2)
    # Which parcels stand at each stage, with the tick they entered it when
    # the parcel stamped it (`Parcel.timestamps`, first occurrence only); the
    # monitor keeps its own first sighting, which a later re-entry resets.
    def stages() -> Dict[str, Dict[str, Optional[int]]]:
        out_stages: Dict[str, Dict[str, Optional[int]]] = {
            "sorting": {}, "storage": {}, "dispatch": {}}
        for parcel in parcels or []:
            status = getattr(parcel, "status", None)
            status = str(getattr(status, "value", status) or "").upper()
            if status == "REGISTERED":
                stage = "sorting"
            elif status == "STORED":
                stage = "storage"
            elif status == "AWAITING_DISPATCH" and not getattr(parcel, "bagged_in", ""):
                stage = "dispatch"
            else:
                continue
            stamps = getattr(parcel, "timestamps", None) or {}
            entered = stamps.get(status.lower())
            out_stages[stage][str(parcel.parcel_id)] = (
                int(entered) if entered is not None else None)
        return out_stages
    out["stages"] = (_read(errors, "stages", stages)
                     if parcels is not None else None)

    def bagged_past_due() -> int:
        return sum(1 for parcel in parcels or []
                   if getattr(parcel, "bagged_in", "")
                   and not getattr(parcel, "loaded_on", "")
                   and getattr(parcel, "due_by", None) is not None
                   and now > int(parcel.due_by))
    out["bagged_past_due"] = (_read(errors, "bagged_past_due", bagged_past_due)
                              if parcels is not None and now is not None else None)

    # ----------------------------------------------- energy and allocation (v2)
    def battery() -> Dict[str, int]:
        robots = list(fleet.all())
        low = sum(1 for r in robots
                  if float(r.battery_level) <= float(getattr(r, "low_battery", 25.0)))
        return {"low": low, "fleet": len(robots)}
    out["battery"] = _read(errors, "battery", battery)

    ready_now = out["ready_tasks"]
    if available is not None and ready_now is not None:
        ready_count = int(ready_now.get("waiting") or 0)
        out["idle_with_work"] = {"available": int(available), "ready": ready_count,
                                 "value": min(int(available), ready_count)}
    else:
        out["idle_with_work"] = None

    def experts() -> List[str]:
        roster_ids = set(str(k) for k in eco.agents.keys())
        return [e for e in EXPERTS if e in roster_ids]
    out["experts"] = _read(errors, "experts", experts)

    # ------------------------------------------------- energy (2026-10-29)
    # By the facility's own cost model (`energy_model`): for each robot on a
    # transport errand, the battery it needs to finish and reach a charge
    # point, against what it has; and the robots that need charge, while a
    # point is free, but cannot reach any free point on what is left.
    def energy() -> Dict[str, Any]:
        model = energy_model(eco)
        if model is None:
            raise ValueError("the energy model could not be read")
        robots = list(fleet.all())
        shortfall: Dict[str, float] = {}
        unreachable: List[str] = []
        for robot in robots:
            level = float(robot.battery_level)
            leg = getattr(robot, "_leg", "")
            dropoff = getattr(robot, "_dropoff", None)
            if robot.current_task and leg in ("to_pickup", "to_dropoff") and dropoff is not None:
                need = errand_need(eco, model, robot, getattr(robot, "_pickup", None), dropoff,
                                   picked=(leg == "to_dropoff"))
                if need is not None:
                    shortfall[robot.robot_id] = round(max(0.0, need - level), 3)
            status = str(getattr(robot.status, "value", robot.status))
            if level <= float(getattr(robot, "low_battery", 25.0)) and status != "CHARGING":
                if any(getattr(s, "occupant", None) in (None, robot.robot_id)
                       for s in env.stations.values()):
                    d = nearest_station(env, robot.current_position, free_only=True,
                                        holder=robot.robot_id)
                    if d is None or d * model["per_cell"] > level:
                        unreachable.append(robot.robot_id)
        levels = [float(r.battery_level) for r in robots]
        return {"shortfall": max(shortfall.values(), default=0.0), "by_robot": shortfall,
                "unreachable": unreachable,
                "fleet_mean": (sum(levels) / len(levels)) if levels else None,
                "model": model}
    out["energy"] = _read(errors, "energy", energy) if env is not None and fleet is not None else None

    # -------------------------------------------------------- structure
    directory = _read(errors, "directory", lambda: eco.bus.directory)
    out["declared_edges"] = (declared_edges(directory)
                             if directory is not None else None)
    return out
