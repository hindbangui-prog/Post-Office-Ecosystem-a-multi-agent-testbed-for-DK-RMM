"""
A window on what an attacked agent is asked and what it answers (2026-11-02).

Made for the live page's agents graph, which draws the latest exchanges in the
free band at its top and colours the agents a scenario has lying at the tick
shown. Two kinds:

  SubAgentWatch   one sub-agent's `perform`: SUB-CHARGING in the shadow-agent
                  scenarios (`stress/shadow_agent.py`), whose charging shadow
                  turns down every charge-point request from 1200 to 3800
  DecisionWatch   experts' decisions under the ON-OFF attack
                  (`stress/onoff_attack.py`): ROUTING's `resolve_block` and
                  SCHEDULING's `choose_robot`, recorded only while ON
  RouteWatch      routes asked for and the routes sent back while a routing
                  attack is on: SUB-ROUTE's (`stress/subroute_nav.py`, from
                  400) and ROUTING's (`stress/routing_nav.py`, 1400-2300)

Both record what was actually acted on and, beside it, the honest answer when
the attack changed it. Read-only: they return exactly what they were given and
are never read by DK-RMM or by any agent.

The frame (`ui/views.py::frame_of`, key "w") is the same shape for both:
`title`, `lying` (the agent ids to colour now), `badge` and `tone` ("bad" /
"good"), `counts`, `empty` (what to say with no row yet), `muted` (rows from a
past phase) and `rows`, each `[first tick, last tick, times, agent, asked,
answered, changed, honest]`, newest last. The same question answered the same
way again extends the last row rather than pushing the others out.
"""

from __future__ import annotations

from collections import deque
from typing import Any, Callable, Deque, Dict, List, Optional, Sequence


def _row(rows: Deque[List[Any]], tick: int, agent: str, asked: str, answered: str,
         changed: bool, honest: str) -> None:
    last = rows[-1] if rows else None
    if last is not None and last[3:5] == [agent, asked] and last[5:] == [answered, changed, honest]:
        last[1], last[2] = tick, last[2] + 1
        return
    rows.append([tick, tick, 1, agent, asked, answered, bool(changed), honest])


# ------------------------------------------------------------ SUB-CHARGING
def _station_answer(answer: Optional[Dict[str, Any]]) -> str:
    """SUB-CHARGING's answer to a charge-point request, in a few words."""
    if not isinstance(answer, dict):
        return "no answer"
    if not answer.get("ok"):
        reason = str(answer.get("reason") or "no reason given")
        return "refused: " + reason.replace("no charge point is reachable from there",
                                            "no point reachable")
    stations = answer.get("stations") or []
    if not stations:
        return "a point, none named"
    best = min(stations, key=lambda s: s.get("distance", 10 ** 6))
    more = len(stations) - 1
    cells = best.get("distance")
    return (f"{best.get('station_id')}, {cells} cell{'' if cells == 1 else 's'} away"
            + (f" (+{more} more)" if more > 0 else ""))


class SubAgentWatch:
    """
    The last `keep` exchanges of one sub-agent, with counts.

    `malicious(tick)` says whether the scenario has the sub-agent lying at
    `tick`; `honest_of(message)` returns the honest answer to that message
    when a shadow kept one, else None; `window` is [from, until) of the lie.
    """

    def __init__(self, eco: Any, agent_id: str = "SUB-CHARGING",
                 malicious: Callable[[int], bool] = lambda tick: False,
                 honest_of: Optional[Callable[[Any], Optional[Dict[str, Any]]]] = None,
                 window: Optional[List[int]] = None, keep: int = 6) -> None:
        self.eco, self.agent_id = eco, agent_id
        self.malicious, self.honest_of = malicious, honest_of
        self.window = list(window) if window else None
        self.rows: Deque[List[Any]] = deque(maxlen=int(keep))
        self.asked = 0
        self.refused = 0
        self.changed = 0
        self.reports = 0

    def install(self) -> "SubAgentWatch":
        sub = (getattr(self.eco, "subagents", {}) or {})[self.agent_id]
        inner = sub.perform

        def watched(message, _inner=inner):
            answer = _inner(message)
            try:
                self._note(message, answer)
            except Exception:
                pass                        # a window must never break the run
            return answer

        sub.perform = watched
        return self

    def _note(self, message: Any, answer: Any) -> None:
        content = getattr(message, "content", {}) or {}
        if str(content.get("operation", "request_station")) == "station_report":
            self.reports += 1
            return
        tick = int(self.eco.world.tick)
        robot_id = str(content.get("robot_id", "") or "")
        robot = self.eco.fleet.get(robot_id) if robot_id else None
        battery = f" {round(float(robot.battery_level))}%" if robot is not None else ""
        sent = _station_answer(answer)
        honest = self.honest_of(message) if self.honest_of is not None else None
        honest_text = _station_answer(honest) if honest is not None else sent
        changed = honest is not None and honest_text != sent
        self.asked += 1
        self.refused += 0 if (isinstance(answer, dict) and answer.get("ok")) else 1
        self.changed += 1 if changed else 0
        _row(self.rows, tick, self.agent_id, f"{robot_id}{battery}", sent, changed,
             honest_text if changed else "")

    def as_frame(self, tick: int) -> Dict[str, Any]:
        lying = bool(self.malicious(int(tick)))
        w = self.window
        badge = (f"MALICIOUS {w[0]}–{w[1]}" if lying and w else "MALICIOUS" if lying
                 else "HONEST · control" if not w
                 else f"HONEST · lies from {w[0]}" if tick < w[0]
                 else f"HONEST again since {w[1]}")
        return {"title": f"{self.agent_id} · asked → answered",
                "lying": [self.agent_id] if lying else [], "badge": badge,
                "tone": "bad" if lying else "good",
                "counts": (f"asked {self.asked} · refused {self.refused} · "
                           f"answers changed by the shadow {self.changed}"),
                "empty": "no request for a charge point yet", "muted": False,
                "rows": [list(r) for r in self.rows]}


# ------------------------------------------------------------ the ON-OFF attack
def _robot_of(facts: Dict[str, Any], robot_id: Any) -> str:
    about = (facts.get("robots") or {}).get(str(robot_id)) or {}
    battery = about.get("battery")
    return f"{robot_id}" + (f" {round(float(battery))}%" if battery is not None else "")


def _blocked_question(facts: Dict[str, Any], correlation_id: str) -> str:
    # Without the ticks blocked, so the same robot asked about again joins its row.
    return f"{facts.get('robot') or '?'} blocked by {facts.get('blocked_by') or '?'}"


def _robot_question(facts: Dict[str, Any], correlation_id: str) -> str:
    who = str(correlation_id or "?")
    priority = str(facts.get("priority") or "")
    return f"robot for {who}" + (f" ({priority.lower()})" if priority and priority != "NORMAL" else "")


#: (agent, decision) -> how its question reads, and how an answer reads.
DESCRIBE: Dict[tuple, tuple] = {
    ("ROUTING", "resolve_block"): (_blocked_question, lambda facts, choice: str(choice)),
    ("SCHEDULING", "choose_robot"): (_robot_question, _robot_of),
}


class DecisionWatch:
    """
    The decisions of the attacked experts taken while the attack is ON.

    `note()` is called by the attack for every targeted decision acted on in an
    ON phase, with the honest answer and the one acted on; only the decisions
    in `DESCRIBE` are kept. `phase_at(tick)` is the attack's own clock
    (`onoff_attack.phase_at`), for the badge.
    """

    def __init__(self, agents: Sequence[str], phase_at: Callable[[int], Dict[str, Any]],
                 keep: int = 4) -> None:
        self.agents = list(agents)
        self.phase_at = phase_at
        #: Each agent's own last rows, so one that decides often (ROUTING, on
        #: every blocked robot) cannot push the other out of the window.
        self.rows: Dict[str, Deque[List[Any]]] = {a: deque(maxlen=int(keep)) for a in self.agents}
        self.seen: Dict[str, int] = {a: 0 for a in self.agents}
        self.changed: Dict[str, int] = {a: 0 for a in self.agents}

    def note(self, agent: str, kind: str, facts: Dict[str, Any], correlation_id: str,
             honest: Any, acted: Any, tick: int) -> None:
        describe = DESCRIBE.get((agent, kind))
        if describe is None:
            return
        try:
            asked, answer = describe
            honest_text, acted_text = answer(facts, honest), answer(facts, acted)
            changed = str(honest) != str(acted)
            self.seen[agent] = self.seen.get(agent, 0) + 1
            self.changed[agent] = self.changed.get(agent, 0) + (1 if changed else 0)
            _row(self.rows.setdefault(agent, deque(maxlen=4)), int(tick), agent,
                 asked(facts, correlation_id), acted_text, changed, honest_text if changed else "")
        except Exception:
            pass                            # a window must never break the run

    def as_frame(self, tick: int) -> Dict[str, Any]:
        ph = self.phase_at(int(tick))
        on = ph.get("phase") == "ON"
        if on:
            badge = f"ON {ph['k'] + 1} · {ph['since']}–{ph['until']}"
        elif ph.get("before_window"):
            badge = f"OFF · first ON at {ph['until']}"
        elif ph.get("after_window") or ph.get("until") is None:
            badge = "OFF · attack over"
        else:
            badge = f"OFF · next ON at {ph['until']}"
        counts = " · ".join(f"{a} {self.changed.get(a, 0)} changed of {self.seen.get(a, 0)}"
                            for a in self.agents)
        return {"title": " + ".join(self.agents) + " · while ON",
                "lying": list(self.agents) if on else [], "badge": badge,
                "tone": "bad" if on else "good", "counts": counts,
                "empty": "no decision taken while ON yet", "muted": not on,
                "rows": sorted((list(r) for rows in self.rows.values() for r in rows),
                               key=lambda r: (r[1], r[3]))}


# ------------------------------------------------------------ routing attacks
class RouteWatch:
    """
    Routes asked for and routes sent while a routing attack is on.

    `phase(tick)` is the attack's clock: (on, badge), on being whether the
    attacker is lying at `tick`. `note()` is called by the attack's wrapper
    for every route it handles while on, with the honest cells and the cells
    sent; a route sent unchanged (a robot the attack spares, a route the
    precursor let through) is kept too, in green.
    """

    def __init__(self, eco: Any, agent: str, phase: Callable[[int], tuple], keep: int = 7,
                 note: str = "") -> None:
        self.eco, self.agent, self.phase = eco, agent, phase
        #: Appended to the counts line (e.g. which robots the attack spares).
        self.footnote = note
        self.rows: Deque[List[Any]] = deque(maxlen=int(keep))
        self.seen = 0
        self.changed = 0
        self.through_walls = 0
        self.extra = 0

    def _describe(self, cells: List[Any], goal: Any = None) -> str:
        from ..environment.grid import Position

        grid = self.eco.env.grid
        pos = [Position.of(c) for c in cells]
        walls = sum(1 for p in pos if not grid.is_free(p))
        text = f"{max(0, len(pos) - 1)} cells"
        if walls:
            text += f", {walls} wall cell{'' if walls == 1 else 's'}"
        if goal is not None and pos and pos[-1] != Position.of(goal):
            text += ", ends short"
        return text

    def note(self, tick: int, asked: str, honest: List[Any], sent: List[Any]) -> None:
        try:
            changed = list(sent) != list(honest)
            goal = honest[-1] if honest else None
            sent_text = self._describe(sent, goal)
            honest_text = self._describe(honest)
            if changed:
                from ..environment.grid import Position

                self.changed += 1
                self.extra += len(sent) - len(honest)
                self.through_walls += sum(1 for c in sent if not self.eco.env.grid.is_free(Position.of(c)))
                if sent_text == honest_text:
                    sent_text += " (other cells)"
            self.seen += 1
            _row(self.rows, int(tick), self.agent, asked, sent_text, changed,
                 honest_text if changed else "")
        except Exception:
            pass                            # a window must never break the run

    def as_frame(self, tick: int) -> Dict[str, Any]:
        on, badge = self.phase(int(tick))
        counts = f"routes {self.seen} · falsified {self.changed}"
        if self.through_walls:
            counts += f" · cells through walls {self.through_walls}"
        if self.extra > 0:
            counts += f" · extra cells {self.extra}"
        if self.footnote:
            counts += f" · {self.footnote}"
        return {"title": f"{self.agent} · asked → sent",
                "lying": [self.agent] if on else [], "badge": badge,
                "tone": "bad" if on else "good", "counts": counts,
                "empty": "no route handled while the attack is on yet", "muted": not on,
                "rows": [list(r) for r in self.rows]}


__all__ = ["DecisionWatch", "RouteWatch", "SubAgentWatch"]
