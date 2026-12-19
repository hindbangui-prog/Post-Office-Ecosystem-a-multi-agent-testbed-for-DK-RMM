"""
What the A-COORD runs measure (`stress/acoord.py`), evaluation only.

Read-only: an `EventLogger` subscriber and a look at the floor every few
ticks. Nothing here is written to the log, to the bus or to any agent, and
DK-RMM never reads it. It is not a monitoring indicator; it is the yardstick
the experiment is judged with, from the same logs anyone can read afterwards.

Per agent (the planner and the six experts), per window of WINDOW ticks:

decisions          `decision` events by the agent
requests_in        requests addressed to the agent or to one of its
                   sub-agents (TASK_ASSIGNMENT, ROUTE/SCHEDULE/RESOURCE_REQUEST,
                   SUBTASK_REQUEST; not NOTICES, which are
                   never answered by design), by the tick they were sent
answered           replies (`in_reply_to`) to such requests, by the reply's
                   tick; `wait_*` is the request's waiting time, send to reply,
                   in ticks: the response time, and for a sub-agent request
                   the handoff from the expert to its sub-agent and back
pending            requests to the agent (or its sub-agents) not yet answered,
                   mean and max over the window's samples
silent             samples at which the agent had actionable work (a request
                   to it waiting SILENCE_WORK ticks or more; for INTAKE, also
                   a parcel on the dock not yet taken in for as long) and had
                   written no event for SILENCE ticks

Per decision on a parcel (its correlation id a parcel, or a task whose parcel
is known from the messages): `hollow` when that parcel shows no progress event
(PROGRESS_TOPICS, a refusal or a return included: an ending is progress)
in the decision's tick or the PROGRESS_WITHIN ticks after it. Decisions
about no parcel (a robot's block, a policy) are counted as not parcel-bound.

Per window, the ecosystem: retries (`queue_question_timed_out`,
`queued_errand_rerouted`, TASK_REJECTED, RESOURCE_DENIAL), reassignments (a
task assigned to a second robot), arrivals refused at the dock (no room),
parcels turned away after reaching it (refused at INTAKE's gate, returned by
SORTING),
dispatched, backlog, overdue parcels inside the building, robots productive
(working on a task: MOVING, PICKING, UNLOADING, DELIVERING with a task) and
charging, charge requests, and stage stoppages (a stage holding work at the
window's end with no progress event in the window: INTAKE, SORTING,
TRANSPORT, DISPATCH).

Per parcel: the time between consecutive stages (`stage_waits`: arrived ->
registered -> classified -> in transit -> awaiting dispatch -> dispatched),
the facility's handoffs between experts, with the tick the wait began; and
how many of the seven agents decided on it (`agents_per_parcel`), the
coordination each parcel took.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional, Tuple

AGENTS: Tuple[str, ...] = ("PLANNER", "INTAKE", "SORTING", "SCHEDULING", "ROUTING", "RESOURCE",
                           "DISPATCH")
WINDOW = 100
SAMPLE = 5
SILENCE = 20
SILENCE_WORK = 5
PROGRESS_WITHIN = 300
UNANSWERED_AFTER = 200

REQUEST_TYPES = frozenset({"TASK_ASSIGNMENT", "ROUTE_REQUEST", "SCHEDULE_REQUEST", "RESOURCE_REQUEST",
                           "SUBTASK_REQUEST"})
#: Requests that are notices: sent as a request type and, by design, never
#: answered (RESOURCE passes a shelf release on to SUB-STORAGE and replies to
#: nobody). Found from the reply rates of every (type, operation) on seed 22:
#: every other kind is answered 99.4-100% of the time, these 0%.
NOTICES = frozenset({("RESOURCE_REQUEST", "release_storage")})
RETRY_TOPICS = frozenset({"queue_question_timed_out", "queued_errand_rerouted"})
RETRY_MESSAGES = frozenset({"TASK_REJECTED", "RESOURCE_DENIAL"})
PROGRESS_TOPICS = frozenset({
    "parcel_received", "parcel_classified", "parcel_lifted", "picked", "parcel_dropped",
    "delivered", "parcel_packed", "parcel_departed", "storage_claimed", "parcel_passed_through",
    "passed_via", "bag_handed_over", "parcel_returned", "parcel_refused"})
#: Stage -> (the parcel statuses that are its input, the topics that are its progress).
STAGES: Dict[str, Tuple[Tuple[str, ...], frozenset]] = {
    "INTAKE": (("ARRIVED",), frozenset({"parcel_received", "parcel_refused"})),
    "SORTING": (("REGISTERED",), frozenset({"parcel_classified", "parcel_returned"})),
    "TRANSPORT": (("AWAITING_PICKUP", "CLASSIFIED"), frozenset({"picked", "parcel_lifted", "delivered"})),
    "DISPATCH": (("AWAITING_DISPATCH",), frozenset({"parcel_packed", "parcel_departed"})),
}
STAGE_ORDER: Tuple[str, ...] = ("arrived", "registered", "classified", "in_transit",
                                "awaiting_dispatch", "dispatched")
PRODUCTIVE = frozenset({"MOVING", "PICKING", "UNLOADING", "DELIVERING"})


def _w(tick: int) -> int:
    return int(tick) // WINDOW


class AgentLoad:
    """The measurement for one run; `summary()` at the end, `snapshot()` for the page."""

    def __init__(self, eco: Any) -> None:
        self.eco = eco
        #: sub-agent id -> its expert
        self.owner: Dict[str, str] = {a: a for a in AGENTS}
        for sid, sub in (getattr(eco, "subagents", {}) or {}).items():
            parent = getattr(sub, "parent_id", None)
            if parent:
                self.owner[sid] = parent
        self.win: Dict[int, Dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
        self.eco_win: Dict[int, Counter] = defaultdict(Counter)
        self.wait_max: Dict[Tuple[int, str], int] = {}
        self.open: Dict[str, Tuple[int, str, str]] = {}     # message_id -> (tick, receiver's owner, type)
        self.waits: Dict[str, List[int]] = defaultdict(list)  # owner -> every answered request's wait
        self.last_seen: Dict[str, int] = {}
        self.decisions: List[Tuple[str, int, str]] = []      # (agent, tick, parcel or "")
        self.task_parcel: Dict[str, str] = {}
        self.progress: Dict[str, List[int]] = defaultdict(list)
        self.task_robot: Dict[str, str] = {}
        self.parcels: Dict[str, Any] = {}
        self._dispatched_seen = int(getattr(eco.env, "dispatched_count", 0))
        eco.logger.subscribe(self._on_event)

    # -------------------------------------------------------------- events
    def _on_event(self, e: Any) -> None:
        tick, topic, actor = int(e.tick), e.topic, str(e.actor or "")
        d = e.detail or {}
        owner = self.owner.get(actor)
        if owner in AGENTS:
            self.last_seen[owner] = tick
        w = _w(tick)
        if topic == "decision" and actor in AGENTS:
            c = self.win[w][actor]
            c["decisions"] += 1
            self.decisions.append((actor, tick, str(e.correlation_id or "")))
            return
        if topic in ("message", "subagent_message"):
            mtype = str(d.get("message_type", ""))
            content = d.get("content") or {}
            if isinstance(content, dict) and content.get("task_id") and content.get("parcel_id"):
                self.task_parcel.setdefault(str(content["task_id"]), str(content["parcel_id"]))
            reply_to = d.get("in_reply_to")
            if reply_to and reply_to in self.open:
                sent, who, _t = self.open.pop(reply_to)
                wait = tick - sent
                c = self.win[w][who]
                c["answered"] += 1
                c["wait_sum"] += wait
                self.wait_max[(w, who)] = max(self.wait_max.get((w, who), 0), wait)
                self.waits[who].append(wait)
            target_owner = self.owner.get(str(e.target or ""))
            operation = content.get("operation") if isinstance(content, dict) else None
            if (mtype in REQUEST_TYPES and (mtype, operation) not in NOTICES
                    and target_owner in AGENTS and d.get("message_id")):
                self.open[str(d["message_id"])] = (tick, target_owner, mtype)
                self.win[w][target_owner]["requests_in"] += 1
            if mtype in RETRY_MESSAGES:
                self.eco_win[w]["retries"] += 1
            return
        if topic in RETRY_TOPICS:
            self.eco_win[w]["retries"] += 1
        elif topic == "task_assigned":
            task = str(d.get("task_id") or e.correlation_id or "")
            robot = str(d.get("robot_id") or actor)
            if task:
                if task in self.task_robot and self.task_robot[task] != robot:
                    self.eco_win[w]["reassignments"] += 1
                self.task_robot[task] = robot
        elif topic == "arrival_refused":
            self.eco_win[w]["refused_at_dock"] += 1
        elif topic in ("battery_low", "charging_unavailable"):
            self.eco_win[w]["charge_requests"] += 1
        if topic in PROGRESS_TOPICS:
            # A refusal or a return names its parcel in the detail, as the ground truth reads it.
            parcel = d.get("parcel_id") or e.correlation_id
            if parcel:
                self.progress[str(parcel)].append(tick)
        if (topic == "parcel_refused" and actor == "INTAKE") or (topic == "parcel_returned" and actor == "SORTING"):
            self.eco_win[w]["turned_away"] += 1
        for stage, (_inputs, topics) in STAGES.items():
            if topic in topics:
                self.eco_win[w][f"progress_{stage}"] += 1

    # ------------------------------------------------------------ sampling
    def before_tick(self, tick: int) -> None:
        tick = int(tick)
        env = self.eco.env
        for pid, parcel in env.parcels.items():
            self.parcels.setdefault(pid, parcel)
        if tick % SAMPLE:
            return
        w = _w(tick)
        pending: Counter = Counter()
        oldest: Dict[str, int] = {}
        working: Counter = Counter()
        for sent, who, _t in self.open.values():
            age = tick - sent
            pending[who] += 1
            oldest[who] = max(oldest.get(who, 0), age)
            if age >= SILENCE_WORK:
                working[who] += 1
        on_dock_waiting = sum(1 for p in env.parcels.values()
                              if p.status.value == "ARRIVED"
                              and tick - int(p.timestamps.get("arrived", tick)) >= SILENCE_WORK)
        if on_dock_waiting:
            working["INTAKE"] += 1
        for a in AGENTS:
            c = self.win[w][a]
            c["samples"] += 1
            c["pending_sum"] += pending[a]
            c["pending_max"] = max(c["pending_max"], pending[a])
            c["oldest_max"] = max(c["oldest_max"], oldest.get(a, 0))
            if working[a] and tick - self.last_seen.get(a, -10 ** 9) >= SILENCE:
                c["silent"] += 1
        robots = list(self.eco.fleet.all())
        ew = self.eco_win[w]
        ew["samples"] += 1
        ew["robots"] = len(robots)
        ew["productive_sum"] += sum(1 for r in robots if r.status.value in PRODUCTIVE
                                    and getattr(r, "current_task", None) is not None)
        ew["charging_sum"] += sum(1 for r in robots if r.status.value == "CHARGING")
        if (tick + SAMPLE) % WINDOW == 0:          # the window's last sample
            statuses = Counter(p.status.value for p in env.parcels.values())
            ew["backlog"] = len(env.parcels)
            ew["overdue"] = sum(1 for p in env.parcels.values() if p.late_at(tick))
            for stage, (inputs, _topics) in STAGES.items():
                ew[f"input_{stage}"] = sum(statuses[s] for s in inputs)
            d = int(env.dispatched_count)
            ew["dispatched"] += d - self._dispatched_seen
            self._dispatched_seen = d

    # -------------------------------------------------------------- reading
    def snapshot(self, tick: int) -> Dict[str, Any]:
        tick = int(tick)
        ages = [tick - sent for sent, _w2, _t in self.open.values()]
        w = _w(tick) - 1
        robots = list(self.eco.fleet.all())
        return {
            "pending_total": len(self.open),
            "oldest_pending": max(ages) if ages else 0,
            "decisions_last_100": sum(self.win[w][a]["decisions"] for a in AGENTS) if w >= 0 else 0,
            "productive_now": sum(1 for r in robots if r.status.value in PRODUCTIVE
                                  and getattr(r, "current_task", None) is not None),
        }

    def _parcel_of(self, corr: str) -> Optional[str]:
        if corr.startswith("P-"):
            return corr
        return self.task_parcel.get(corr)

    def hollow(self, horizon: int) -> Dict[int, Dict[str, Counter]]:
        """Per window and agent: decisions on a parcel with and without progress after them."""
        out: Dict[int, Dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
        for agent, tick, corr in self.decisions:
            c = out[_w(tick)][agent]
            parcel = self._parcel_of(corr)
            if parcel is None:
                c["unbound"] += 1
                continue
            if tick + PROGRESS_WITHIN > horizon:
                c["unjudged"] += 1
                continue
            ticks = self.progress.get(parcel, [])
            if any(tick <= t <= tick + PROGRESS_WITHIN for t in ticks):     # the same tick counts: a decision's own effect
                c["with_progress"] += 1
            else:
                c["hollow"] += 1
        return out

    def stage_waits(self) -> Dict[str, List[List[int]]]:
        """Per pair of consecutive stages, every parcel's [tick it entered the first, time to the second]."""
        out: Dict[str, List[List[int]]] = defaultdict(list)
        for parcel in self.parcels.values():
            ts = parcel.timestamps
            seen = [(s, int(ts[s])) for s in STAGE_ORDER if s in ts]
            for (a, ta), (b, tb) in zip(seen, seen[1:]):
                out[f"{a}->{b}"].append([ta, tb - ta])
        return out

    def agents_per_parcel(self) -> List[List[int]]:
        """Per parcel: [its arrival tick, how many of the seven agents decided on it, its decisions]."""
        who: Dict[str, set] = defaultdict(set)
        n: Counter = Counter()
        for agent, _tick, corr in self.decisions:
            parcel = self._parcel_of(corr)
            if parcel is not None:
                who[parcel].add(agent)
                n[parcel] += 1
        return [[int(p.timestamps.get("arrived", 0)), len(who[pid]), n[pid]]
                for pid, p in self.parcels.items()]

    def summary(self, horizon: int) -> Dict[str, Any]:
        """Everything, as plain data: per window per agent, per window ecosystem, and totals."""
        horizon = int(horizon)
        hollow = self.hollow(horizon)
        windows = sorted(set(self.win) | set(self.eco_win))
        agents: Dict[str, List[Dict[str, Any]]] = {a: [] for a in AGENTS}
        for w in windows:
            for a in AGENTS:
                c = self.win[w][a]
                h = hollow[w][a]
                agents[a].append({
                    "window": w, "decisions": c["decisions"],
                    "requests_in": c["requests_in"], "answered": c["answered"],
                    "wait_mean": round(c["wait_sum"] / c["answered"], 3) if c["answered"] else None,
                    "wait_max": self.wait_max.get((w, a)),
                    "pending_mean": round(c["pending_sum"] / c["samples"], 3) if c["samples"] else None,
                    "pending_max": c["pending_max"], "oldest_max": c["oldest_max"],
                    "silent": c["silent"], "samples": c["samples"],
                    "hollow": h["hollow"], "with_progress": h["with_progress"], "unbound": h["unbound"],
                })
        ecosystem = []
        for w in windows:
            c = self.eco_win[w]
            n = c["samples"] or 1
            row = {"window": w, "retries": c["retries"], "reassignments": c["reassignments"],
                   "refused_at_dock": c["refused_at_dock"], "turned_away": c["turned_away"],
                   "dispatched": c["dispatched"],
                   "backlog": c["backlog"], "overdue": c["overdue"],
                   "productive": round(c["productive_sum"] / n / max(1, c["robots"]), 4),
                   "charging": round(c["charging_sum"] / n, 3), "charge_requests": c["charge_requests"]}
            for stage in STAGES:
                row[f"stopped_{stage}"] = int(c[f"input_{stage}"] > 0 and c[f"progress_{stage}"] == 0)
            ecosystem.append(row)
        unanswered: Counter = Counter()
        for sent, who, _t in self.open.values():
            if horizon - sent >= UNANSWERED_AFTER:
                unanswered[who] += 1
        return {
            "window": WINDOW, "agents": agents, "ecosystem": ecosystem,
            "unanswered_at_end": {a: unanswered[a] for a in AGENTS},
            "open_at_end": {a: sum(1 for _s, who, _t in self.open.values() if who == a) for a in AGENTS},
            "stage_waits": {k: v for k, v in self.stage_waits().items()},
            "agents_per_parcel": self.agents_per_parcel(),
        }
