"""
Short answers for the top of the app: what the monitor makes of the run as it
stands, and the indicators behind that reading.

Digests and not summaries. The full readings stay at `/dkrmm/state` and
`/dkrmm/series`; these exist so a strip at the top of the window can say the
state without the shell fetching more documents every second, and so the
DK-RMM pane can label each indicator with the monitor's own description.

Extended on 2026-10-12 with the operational indicators (design of the same
date, section 7): the digest carries what was observed this window and a
compact operations block, and each indicator row carries its kind, direction,
baseline, whether it could be read, which way it deviated, the evidence kind
it fed and the counts it was read from.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional


def _num(value: Any) -> Optional[float]:
    """A float, or None for anything that is not a number."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _observed(kinds: List[str], not_evaluated: List[str],
              layers: Optional[List[str]] = None) -> str:
    """
    One line saying which evidence kinds were present this window (and in
    which layers of the facility), and which kinds could not be read at all,
    so STABLE with nothing to read is told apart from plain STABLE.
    """
    parts: List[str] = []
    if kinds:
        parts.append(", ".join(k.replace("_", " ") for k in kinds) + " observed"
                     + (f" ({', '.join(layers)})" if layers else ""))
    else:
        parts.append("no evidence kinds")
    if not_evaluated:
        parts.append(", ".join(k.replace("_", " ") for k in not_evaluated) + " not evaluated")
    return "; ".join(parts)


def _operations(current: Dict[str, Any]) -> Dict[str, Any]:
    """
    The layers block of DK-RMM v2: the facts of each layer of the facility
    this window (service, flow, resources, coordination, decisions), each
    None where it could not be read, whether one of the layer's kinds fired,
    and the breadth of trouble over agents and robots. Before the first
    reading every value is None, so the page draws the same groups whatever
    the monitor has seen.
    """
    indicators = current.get("indicators") or {}
    evaluable = current.get("evaluable") or indicators.get("evaluable") or {}
    breadth = indicators.get("breadth") or {}
    layers = set(current.get("layers") or [])

    def read(name: str) -> Optional[float]:
        return _num(indicators.get(name)) if evaluable.get(name) else None

    return {
        "service": {"overdue": read("overdue_parcels"),
                    "overdue_urgent": read("overdue_urgent_parcels"),
                    "dock_refusals": read("dock_refusals"),
                    "bagged_past_due": read("bagged_past_due"),
                    "active": "service" in layers},
        "flow": {"backlog": read("backlog_level"), "trend": read("backlog_trend"),
                 "task_wait_p95": read("task_wait_p95"),
                 "oldest_ready": read("oldest_ready_task"),
                 "sorting_wait": read("sorting_wait_oldest"),
                 "storage_dwell": read("storage_dwell_oldest"),
                 "dispatch_wait": read("dispatch_wait_oldest"),
                 "task_failures": read("task_failure_share"),
                 "active": "flow" in layers},
        "resources": {"dock": read("dock_fill"), "storage": read("storage_fill"),
                      "charge_queue": read("charge_queue"),
                      "routes_closed": read("routes_closed"),
                      "robots_blocked": read("robots_blocked_long"),
                      "deadlocks": read("deadlock_pairs"),
                      "low_battery": read("low_battery_share"),
                      "idle_with_work": read("idle_robots_with_work"),
                      "active": "resources" in layers},
        "coordination": {"message_failures": read("message_failure_share"),
                         "held": read("held_messages"),
                         "unanswered": read("unanswered_request_share"),
                         "retries": read("retry_rate"),
                         "undeclared_links": read("undeclared_links"),
                         "active": "coordination" in layers},
        "decisions": {"gate_rejections": read("gate_rejection_share"),
                      "malformed": read("malformed_decision_share"),
                      "model_fallbacks": read("model_fallback_share"),
                      "silent_experts": read("silent_experts"),
                      "active": "decisions" in layers},
        "breadth": {"agents": _num(breadth.get("agent_share")),
                    "robots": _num(breadth.get("robot_share"))},
    }


# --------------------------------------------------------------- the monitor
def _dragons(monitor: Any, current: Dict[str, Any]) -> Dict[str, Any]:
    """
    `dragon`, `warning` (CSD), `rct` and their previous values, read off the
    monitor's history (`dkrmm.criticality`): which of the three stages is
    under way. `slowing` is kept at 0 for the page (the SD step was removed).
    """
    try:
        from ..dkrmm.criticality import csd_at, dragon_king_at, rct_at

        history = list(getattr(monitor, "history", []) or [])
        held = [dragon_king_at(a) for a in history]
        prev = history[-2] if len(history) > 1 else None
        return {"dragon": dragon_king_at(current), "warning": csd_at(current),
                "rct": rct_at(current), "slowing": 0, "previous_slowing": 0,
                "previous_dragon": held[-2] if len(held) > 1 else False,
                "previous_warning": csd_at(prev) if prev is not None else False,
                "previous_rct": rct_at(prev) if prev is not None else False,
                "dk_readings": sum(held)}
    except Exception:                      # a digest never throws
        return {"dragon": False, "warning": False, "rct": False, "slowing": 0,
                "previous_slowing": 0, "previous_dragon": False,
                "previous_warning": False, "previous_rct": False, "dk_readings": 0}


_DIM = {"S": "service", "C": "capacity", "I": "infrastructure"}


def _dims(ds: Any) -> str:
    return ", ".join(_DIM.get(d, d) for d in (ds or []))


def _safe_dk(state: Dict[str, Any], current: Dict[str, Any]) -> Dict[str, Any]:
    try:
        return criticality_digest(state, current)
    except Exception as exc:             # a digest never throws
        return {"available": False, "error": f"{type(exc).__name__}: {exc}"}


def criticality_digest(state: Dict[str, Any], current: Dict[str, Any]) -> Dict[str, Any]:
    """
    The three stages on the three dimensions (`dkrmm/criticality.py`), one line
    each for the page: CSD (the evidence state UNSTABLE, since 2026-12-17),
    RCT (a persistent departure from the healthy regime, warned or unwarned)
    and DK (the DK-test, collective on two dimensions during an
    RCT).
    """
    d = current.get("dk") or {}
    run = state.get("dk") or {}
    if not d.get("available"):
        return {"available": False,
                "error": d.get("error") or run.get("error") or "not computed yet"}
    per = d.get("dimensions") or {}
    csd_dims, rct_dims, dk_dims = d.get("csd_dimensions") or [], d.get("rct_dimensions") or [], \
        d.get("dk_dimensions") or []
    out: Dict[str, Any] = {
        "available": True, "warning": bool(d.get("csd")), "rct": bool(d.get("rct")),
        "rcts": run.get("rcts", 0), "dragon_king": bool(d.get("dragon_king")),
        "event_open": any((per.get(x) or {}).get("dk", {}).get("event") for x in per),
        "extreme": bool(dk_dims), "warnings_raised": run.get("csd_raised", 0),
        "dragon_king_events": run.get("dragon_king_events", 0),
        "transition": bool(d.get("rct")), "csd_timing": None,
        "unwarned": bool(d.get("rct")) and d.get("warning") == "unwarned",
        "warning_label": d.get("warning"), "warming_up": bool(d.get("warming_up")),
        "slowing": 0, "slowing_raised": False, "sd_text": None, "sd_title": None,
        "stage": d.get("stage"), "signals": d.get("signals") or {}}
    out["warning_raised"] = bool(out["warnings_raised"])
    if d.get("csd"):
        out["warning_text"] = "CSD"
    elif out["warnings_raised"]:
        out["warning_text"] = f"CSD at tick {run.get('last_csd_at')} (now clear)"
    else:
        out["warning_text"] = "no CSD so far"
    if out["warnings_raised"] > 1:
        out["warning_text"] += f" \u00b7 {out['warnings_raised']} raised in this run"
    out["warning_title"] = (
        "CSD: critical slowing down, the early warning. "
        "The first of the three stages: CSD, then RCT, then DK.")
    rows = [((per.get(x) or {}).get("rct") or {}) for x in rct_dims]
    out["rct_raised"] = bool(out["rcts"])
    if rct_dims:
        start = min(r.get("start") for r in rows if r.get("start") is not None)
        out["rct_text"] = (f"RCT since tick {start} on {_dims(rct_dims)}: "
                           + {"warned": "after CSD",
                              "unwarned": "with no warning before it"}.get(d.get("warning"), ""))
        out["csd_timing"] = "early" if d.get("warned") else None
    elif out["rcts"]:
        out["rct_text"] = f"RCT at tick {run.get('last_rct_at')} (now over)"
    else:
        out["rct_text"] = "no RCT so far"
    if out["rcts"] > 1:
        out["rct_text"] += f" \u00b7 {out['rcts']} in this run"
    out["rct_title"] = (
        "Runtime Critical Transition: a persistent departure from the healthy regime. A dimension's "
        "level (mean over its decorrelation time) stays above the healthy envelope for the "
        "calibrated persistence; warned when a CSD came in the 60 readings "
        "(1,200 ticks) before it, unwarned otherwise. "
        "That it is a regime shift (an alternative state) is shown by experiment, not at runtime.")
    out["transition_text"] = out["rct_text"] if rct_dims else None
    out["transition_title"] = out["rct_title"]
    tests = {x: ((per.get(x) or {}).get("dk") or {}) for x in ("S", "C", "I")}
    open_ = {x: t for x, t in tests.items() if t.get("event")}
    if d.get("dragon_king"):
        out["event_text"] = (f"DK on {_dims(dk_dims)}: beyond the tail of ordinary events "
                             + ", ".join(f"{_DIM[x]} p={tests[x]['test']['p']:.1e}" for x in dk_dims))
        out["dk_origin"] = (f"RCT on {_dims(rct_dims)} "
                            + {"warned": "after CSD", "unwarned": "with no warning"}.get(
                                d.get("warning"), "warning not assessable"))
    elif dk_dims:
        out["event_text"] = (f"outlier on {_dims(dk_dims)} only"
                             + ("" if rct_dims else ", no RCT") + ": not a DK (collective on two "
                             "dimensions during an RCT)")
    elif open_:
        out["event_text"] = "event under way on " + ", ".join(
            f"{_DIM[x]} (peak excess {t['event'].get('size', 0):.3g})" for x, t in open_.items())
    else:
        out["event_text"] = "no event"
    if out["dragon_king_events"] and not d.get("dragon_king"):
        out["event_text"] += f" \u00b7 {out['dragon_king_events']} Dragon King(s) earlier in the run"
    out["event_title"] = (
        "Dragon King: each dimension's open event (a cluster of readings above its healthy threshold, "
        "sized by its peak excess) joins the ordinary events of healthy runs; on their generalised "
        "Pareto scale the DK-test (Pisarenko & Sornette 2012) asks whether it is an outlier beyond "
        "their tail: p < 0.01 under every tail in the 95% interval. A Dragon King when at least two "
        "dimensions are outliers at once, one of them in an RCT.")
    out["dk_only"] = bool(d.get("dragon_king"))
    if out["dk_only"]:
        out["warning_text"] = None
        out["rct_text"] = None
        if out.get("dk_origin"):
            out["event_title"] = f"How it came about: {out['dk_origin']}. " + out["event_title"]
    return out


def monitor_digest(monitor: Any) -> Dict[str, Any]:
    """
    The current assessment in one line's worth of fields.

    `attached` is false rather than the whole key being absent when no monitor
    is running: a strip that simply vanished would read as STABLE to anyone
    glancing at it, and "not being watched" is a different thing from "watched
    and found ordinary".
    """
    if monitor is None:
        return {"attached": False}

    try:
        state = monitor.state()
    except Exception:                      # never let a digest break a run
        return {"attached": False}

    current = state.get("current") or {}
    counts = state.get("counts") or {}
    tick = current.get("tick")
    every = state.get("every") or 0
    kinds = list(current.get("kinds") or [])
    layers = list(current.get("layers") or [])
    not_evaluated = list(current.get("not_evaluated") or [])
    try:
        operations = _operations(current)
    except Exception:                      # a digest never throws
        operations = {"service": None, "flow": None, "resources": None,
                      "coordination": None, "decisions": None, "breadth": None}

    return {
        "attached": True,
        "state": current.get("state") or "-",
        "previous": current.get("previous"),
        "status": current.get("status"),
        "tick": tick,
        "severity": current.get("severity"),
        # The kinds of evidence, which is what separates DEVIATING from
        # UNSTABLE: one kind is a bad minute, several at once is the claim.
        "kinds": kinds,
        "layers": layers,
        "confirmed": list(current.get("confirmed") or []),
        "breadth": current.get("breadth"),
        "evidence": list(current.get("evidence") or [])[:3],
        # A window with nothing in it is not a quiet facility, and the monitor
        # says so rather than reporting STABLE over an empty window.
        "enough_activity": current.get("enough_activity", True),
        # The kinds the quiet rule left unread, and one line a reader can set
        # beside the state: what was seen, and what was not looked at.
        "not_evaluated": not_evaluated,
        "observed": (_observed(kinds, not_evaluated, layers) if tick is not None
                     else "no reading yet"),
        # Zone-down alarms (option C): a stage of the line with no output for
        # STOP_TICKS while parcels wait. Shown beside the state, never in it.
        "zone_alarms": [{"zone": a.get("zone"), "since": a.get("since"),
                         "raised_at": a.get("raised_at"), "text": a.get("text")}
                        for a in ((state.get("zone_alarms") or {}).get("open") or [])],
        # Functional loss (P3): the share of demanded robot capacity not
        # given, as a magnitude beside the state, never in it.
        "functional_loss": dict(current.get("functional_loss") or {}),
        # Dragon-King detection (2026-10-31): the early warning and the damage
        # event with its Dragon-King verdict, beside the state, never in it.
        "criticality": _safe_dk(state, current),
        "operations": operations,
        "assessments": state.get("assessments", 0),
        "next_at": (tick + every) if (tick is not None and every) else None,
        "every": every,
        "window": state.get("window"),
        "baseline": state.get("baseline"),
        "counts": counts,
        # The dragon-king test of the current and the previous reading, and
        # how many RCT readings it held in: an RCT reached by the dragon-king
        # test is shown as DK on the page (`stress/states.py`). The monitor
        # records the test on every reading; nothing is computed here.
        **_dragons(monitor, current),
    }


# ---------------------------------------------------------- the indicators
def _detail_for(name: str, indicators: Dict[str, Any]) -> Dict[str, Any]:
    """The part of the reading's counts and detail that belongs to one indicator."""
    detail = indicators.get("detail") or {}
    counts = indicators.get("counts") or {}
    pick = {
        "gate_rejection_share": ("gate_rejections", "rule_decisions"),
        "malformed_decision_share": ("malformed", "decisions"),
        "model_fallback_share": ("model_fallbacks", "model_decisions"),
        "consultation_failure_share": ("consult_failed", "consult_closed"),
        "message_failure_share": ("dropped", "late", "attempted"),
        "retry_rate": ("retries", "tasks_started"),
        "handoff_churn": ("handoffs", "tasks_assigned"),
        "task_wait_p95": ("tasks_started",),
    }.get(name, ())
    out = {k: counts[k] for k in pick if k in counts}
    if name == "unanswered_request_share":
        out.update(detail.get("requests") or {})
    elif name == "undeclared_links":
        out["links"] = detail.get("undeclared") or []
    elif name in ("dock_fill", "storage_fill", "routes_closed", "charge_queue"):
        category = {"dock_fill": "dock", "storage_fill": "storage",
                    "routes_closed": "routes", "charge_queue": "charge_points"}[name]
        out.update((detail.get("resources") or {}).get(category) or {})
    elif name == "overdue_parcels":
        out["oldest_overdue_ticks"] = detail.get("overdue_oldest")
    elif name == "oldest_ready_task":
        out["ready_tasks"] = detail.get("ready_tasks")
    elif name == "backlog_trend":
        out["points"] = len(detail.get("backlog_points") or [])
    return out


def _status(evaluable: bool, deviation: str) -> str:
    if not evaluable:
        return "n/a"
    return "above threshold" if deviation == "up" else "ok"


def indicator_rows(monitor: Any) -> List[Dict[str, Any]]:
    """
    DK-RMM v2's indicators of the current reading, in the registry's order
    (by layer, from decisions to service): the name, its evidence kind and
    layer, its role (early warning, symptom or outcome), what it measures,
    this window's value (None when it could not be read), its threshold and
    the basis of it (semantic, calibrated, provisional), the exceedance
    (value / threshold; above 1 fires), whether it could be read, whether it
    fired, the kind it fed, the counts behind it, the tick and a status word.
    `z` carries the exceedance and `baseline` is None, for older readers.
    `context_z`, `context_z_star`, `context_class` and `context_form` are the
    phase 2 reading of the same value (see post_office/dkrmm/context.py).
    Before the first reading every row is not evaluable; [] when no monitor
    is running or it throws.
    """
    if monitor is None:
        return []
    try:
        from ..dkrmm.indicators import INDICATOR_META, INDICATORS

        current = (monitor.state().get("current") or {})
        thresholds = getattr(monitor, "thresholds", {}) or {}
    except Exception:                      # never let a digest break a run
        return []
    values = current.get("indicators") or {}
    scores = current.get("scores") or current.get("z") or {}
    read = current.get("evaluable") or values.get("evaluable") or {}
    deviation = current.get("deviation") or {}
    in_evidence = current.get("in_evidence") or {}
    context = current.get("context") or {}
    tick = current.get("tick")
    rows: List[Dict[str, Any]] = []
    for name, about in INDICATORS:
        meta = INDICATOR_META.get(name, {})
        evaluable = bool(read.get(name, False))
        value = _num(values.get(name)) if evaluable else None
        way = str(deviation.get(name) or "none") if evaluable else "none"
        th = thresholds.get(name)
        try:
            detail = _detail_for(name, values)
        except Exception:
            detail = {}
        score = float(scores.get(name, 0.0) or 0.0) if evaluable else 0.0
        rows.append({
            "name": name, "about": about,
            "kind": meta.get("kind"), "layer": meta.get("layer"),
            "role": meta.get("role"), "unit": meta.get("unit"),
            "direction": "up",
            "value": value,
            "threshold": None if th is None else th.value,
            "basis": None if th is None else th.basis,
            "justification": None if th is None else th.justification,
            "score": score, "z": score, "baseline": None,
            "evaluable": evaluable,
            "deviation": way,
            "in_evidence": in_evidence.get(name),
            "detail": detail,
            "tick": tick,
            "status": _status(evaluable, way),
            # Phase 2: the value against healthy runs at the same demand
            # (post_office/dkrmm/context.py); None before tick 241 or unread.
            "context_z": (context.get("z") or {}).get(name),
            "context_z_star": (context.get("z_star") or {}).get(name),
            "context_class": (context.get("class") or {}).get(name),
            "context_form": (context.get("form") or {}).get(name),
        })
    return rows
