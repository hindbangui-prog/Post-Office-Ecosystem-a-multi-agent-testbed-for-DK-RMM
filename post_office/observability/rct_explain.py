"""
What drove a DK-RMM reading, read back out of the event log.

DK-RMM says a window deviated and by how much; it does not say which events
or which agents were behind it. This reads the same
window of the log and lays that out, for a person looking at one reading. It is
an explanation, not a second monitor: nothing here feeds DK-RMM, and DK-RMM's
windows, thresholds and states are read, never changed.

For a reading at tick T it reports:

- the events of the window (T - WINDOW, T], grouped by the evidence kind each
  one feeds (DK-RMM v2's kinds an event can feed), by type and by agent;
- the trouble in the window against the windows DK-RMM compared it with,
  which shows a jump that is really a return to normal after a quiet stretch.

An explanation is evidence, not proof of cause. The causal test is a control run.
"""

from __future__ import annotations

import threading
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Set

from ..dkrmm.indicators import INDICATOR_META as V2_META
from ..dkrmm.indicators import KIND_NAMES as V2_KIND_NAMES
from ..dkrmm.indicators import KINDS as V2_KINDS
from ..dkrmm.indicators import OWNERSHIP as V2_OWNERSHIP
from ..dkrmm.monitor import BASELINE, EVERY, WINDOW

#: DK-RMM v2's evidence kinds, in its order, and what each one means. Only
#: the kinds an event can feed are listed against events here; the kinds read
#: from the state of the building (capacity, flow, service) have no events of
#: their own and are explained by the reading's indicators instead.
KIND_ORDER = tuple(V2_KIND_NAMES)
KIND_ABOUT = {kind: V2_KINDS[kind]["about"] for kind in V2_KIND_NAMES}

_ROBOT_PREFIX = "R"


def _is_robot(name: str) -> bool:
    return bool(name) and name[0] == _ROBOT_PREFIX and name[1:].isdigit()


def _governed(event) -> bool:
    detail = getattr(event, "detail", None) or {}
    return event.topic == "decision" and str(detail.get("validation") or "") in (
        "policy", "state")


def kinds_of(event) -> List[str]:
    """The evidence kind this event feeds, as DK-RMM v2 counts it (at most one)."""
    topic = event.topic
    detail = getattr(event, "detail", None) or {}
    if topic == "decision":
        stage = str(detail.get("validation") or "")
        if stage == "schema":
            return ["decision_reliability"]
        if stage in ("policy", "state"):
            return ["governance_pressure"]
        return []
    if topic == "agent_message_received" and not int(detail.get("late_by") or 0):
        return []
    if topic == "blocked":
        # The monitor times a block from the robot's status every tick
        # (`robots_blocked_long`); the robot's `blocked` reports are the events
        # behind it.
        return ["fleet_degradation"]
    owner = V2_OWNERSHIP.get(topic)
    if owner is None:
        return []
    if owner in ("parcel_rejections",) and event.actor == "ENVIRONMENT":
        return []
    return [V2_META[owner]["kind"]]


def _trouble_in(events: Iterable, lo: int, hi: int) -> int:
    return sum(1 for e in events if lo < e.tick <= hi and kinds_of(e))


def explain(events: List, tick: int, window: int = WINDOW, every: int = EVERY,
            baseline: int = BASELINE) -> Dict[str, Any]:
    """The explanation of the reading at `tick` (see the module docstring)."""
    events = [e for e in events if isinstance(getattr(e, "tick", None), int)]
    lo, hi = tick - window, tick

    inside = [e for e in events if lo < e.tick <= hi]
    trouble = [e for e in inside if kinds_of(e)]

    # By kind, then by topic, then by agent.
    grouped: Dict[str, Dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    for e in trouble:
        for kind in kinds_of(e):
            grouped[kind][e.topic][e.actor or "?"] += 1
    kinds = []
    for kind in KIND_ORDER:
        if kind not in grouped:
            continue
        topics = [{"topic": topic, "count": sum(agents.values()),
                   "agents": [[a, n] for a, n in agents.most_common(6)]}
                  for topic, agents in sorted(grouped[kind].items(),
                                              key=lambda kv: -sum(kv[1].values()))]
        kinds.append({"kind": kind, "about": KIND_ABOUT[kind],
                      "count": sum(t["count"] for t in topics), "topics": topics})

    # Chatter: messages in the window.
    messages = [e for e in inside if e.topic in ("message", "subagent_message")]

    # The windows DK-RMM compared this one with.
    ends = [hi - every * k for k in range(1, baseline + 1) if hi - every * k - window >= 0]
    counts = [_trouble_in(events, end - window, end) for end in ends]
    base = {"windows": len(counts), "this": len(trouble),
            "mean": round(sum(counts) / len(counts), 1) if counts else None,
            "min": min(counts) if counts else None, "max": max(counts) if counts else None}

    # The run starts at tick 0, so an early reading's window starts there too
    # (its tick-0 events are counted above).
    return {"tick": tick, "window": [max(0, lo + 1), hi], "events": len(inside),
            "trouble": len(trouble), "kinds": kinds,
            "messages": len(messages), "baseline": base,
            "summary": _summary(trouble, base)}


def _summary(trouble, base) -> str:
    total = len(trouble)
    if not total:
        return "No trouble events in this window."
    parts = []
    # The single most common kind of trouble event, counted once per event.
    topic, count = Counter(e.topic for e in trouble).most_common(1)[0]
    who = ", ".join(a for a, _ in Counter(
        e.actor or "?" for e in trouble if e.topic == topic).most_common(3))
    parts.append(f"Mostly {topic.replace('_', ' ')} ({count} of {total} trouble "
                 f"events; {who})")
    if base["mean"] is not None:
        if base["mean"] and base["this"] >= 3 * base["mean"]:
            parts.append(f"{base['this']} trouble events against a quiet baseline "
                         f"(mean {base['mean']}, range {base['min']}–{base['max']})")
        else:
            parts.append(f"{base['this']} trouble events against a baseline mean of "
                         f"{base['mean']} (range {base['min']}–{base['max']})")
    return "; ".join(parts) + "."


# ------------------------------------------------------------------ reading
_CACHE: Dict[str, Dict[str, Any]] = {}
#: The tick thread (saving an RCT) and request threads (/dkrmm/rcts,
#: /dkrmm/explain) read the cache at once; one read at a time keeps a log's
#: events from being appended twice.
_CACHE_LOCK = threading.Lock()


def events_from_log(path: str, run_id: str = "") -> List:
    """
    Every event in a run's JSON-lines log, read incrementally.

    The whole log is needed, not only the window: a task's parcel is named when
    the task is created, which can be long before the reading. Kept per path
    with the offset reached, so a second click reads only what was appended.
    Each caller gets its own copy of the list.
    """
    with _CACHE_LOCK:
        return list(_read_log(path, run_id))


def _read_log(path: str, run_id: str) -> List:
    """`events_from_log`'s read and cache update; the caller holds `_CACHE_LOCK`."""
    import json
    import os
    from types import SimpleNamespace

    entry = _CACHE.get(path)
    size = os.path.getsize(path)
    # A new or rewritten log -- a Reset or a new run writes the file afresh,
    # and may already have grown past where the old one was read to.
    if (entry is None or size < entry["offset"]
            or (run_id and entry.get("run_id") not in ("", run_id))):
        entry = {"offset": 0, "events": [], "run_id": run_id}
        _CACHE[path] = entry
    with open(path, "rb") as handle:
        handle.seek(entry["offset"])
        chunk = handle.read()
    # Only whole lines: the last one may still be being written.
    end = chunk.rfind(b"\n") + 1
    for line in chunk[:end].splitlines():
        try:
            raw = json.loads(line)
        except ValueError:
            continue
        raw["detail"] = raw.get("detail") or {}
        entry["events"].append(SimpleNamespace(**raw))
    entry["offset"] += end
    return entry["events"]


def wall_clock_at(events: List, ticks: Iterable[int]) -> Dict[int, str]:
    """The clock time each tick was reached: the last event logged at or before it."""
    last_at: Dict[int, str] = {}
    for e in events:
        clock = getattr(e, "wall_clock", "") or ""
        if clock and isinstance(getattr(e, "tick", None), int):
            last_at[e.tick] = clock
    known = sorted(last_at)
    out: Dict[int, str] = {}
    import bisect
    for tick in ticks:
        i = bisect.bisect_right(known, tick) - 1
        out[tick] = last_at[known[i]] if i >= 0 else ""
    return out
