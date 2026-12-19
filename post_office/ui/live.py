"""
The live page, served off a running simulation.

`shell_html(runner)` is the page at `GET /`: the run line, the controls, the
scenario strip with DK-RMM's verdict, and the panes. The first pane is the
floor (`robots_html`: the replay page, the interaction graph, the facility map
and the robot cards, with a script appended that follows the run), carried in
the shell as an `srcdoc`. The DK-RMM pane is filled here once, from what the
runner published, and then kept current by the page itself from `/dkrmm/*`.
Runtime communication is filled by the page alone, over the events the
WebSocket relays and `GET /events` backfills.

Nothing here reads the live ecosystem: `runner.last_frame`, `runner.static`
and the runner's lock-free accessors are all it uses, so the page is served
at once while a tick is in progress.

Two pages of their own are served beside the shell: `trajectory_html` (the
source's trajectory template, `ui/trajectory.html`, with its data slot filled
from the event logger by `views.trajectory_data`) and `rcts_html` (the RCT log
page, `ui/rcts.html`, which fetches everything it shows itself). They are the
last two panes, the Trajectory and RCT log tabs, loaded into iframes by the
page when first opened (`/ui/trajectory`, `/ui/rcts`).
"""

from __future__ import annotations

import json
import os
import traceback
from html import escape
from typing import Any, Callable, Dict, List

from ..config.settings import (C2NEAR_PRESETS, COLLAPSE_PRESETS, DK_PRESETS, ROUTING_PRESETS,
                               SHADOW_PRESETS, SUBROUTE_PRESETS, SURGE_PRESETS, TRIGGERED_PRESETS,
                               ACOORD_PRESETS,
                               scenarios,
                               ui_scenarios)
from . import views

HERE = os.path.dirname(os.path.abspath(__file__))


def _read(name: str) -> str:
    with open(os.path.join(HERE, name), "r", encoding="utf-8") as handle:
        return handle.read()


def _e(value: Any) -> str:
    return escape("" if value is None else str(value), quote=True)


def dk_view_of(runner: Any = None) -> Any:
    """
    DK-RMM's view on the page built for `runner`: `"four"` under a study
    preset (the C2-NEAR conditions, the collapse, surge, DK, shadow, routing, SUB-ROUTE and A-COORD scenarios), where a RECOVERY
    reading is shown as STABLE (`stress/states.py`), None on Normal and
    without a runner, where the monitor's five states are shown as they are.
    """
    preset = str(getattr(runner, "preset", "") or "")
    return ("four" if preset in C2NEAR_PRESETS or preset in COLLAPSE_PRESETS
            or preset in SURGE_PRESETS or preset in DK_PRESETS
            or preset in SHADOW_PRESETS or preset in ROUTING_PRESETS
            or preset in TRIGGERED_PRESETS or preset in SUBROUTE_PRESETS
            or preset in ACOORD_PRESETS else None)


def _dk_word(runner: Any, state: Any, dragon: Any = False, warning: Any = False,
             rct: Any = False, slowing: Any = False) -> Any:
    """
    A state word in the page's view for `runner`: RECOVERY shown as STABLE
    under a study preset, as it is on Normal; on both, DK for a Dragon-King
    event under way, RCT for a damage event that started after a CSD, CSD
    for the early warning up, and the monitor's own RCT shown as UNSTABLE
    (`stress/states.py`).
    """
    from ..stress.states import dk_state, four_state

    if not state:
        return state
    word = four_state(state) if dk_view_of(runner) == "four" else state
    return dk_state(word, dragon, warning, rct, slowing)


# ---------------------------------------------------------------- the shell
def scenario_options(runner: Any = None) -> str:
    """
    The scenario selector's options, from `ui_scenarios()`: the ones the page
    offers (`UI_PRESETS`).
    """
    return "".join(f'<option value="{_e(key)}">{_e(label)}</option>'
                   for key, label in ui_scenarios())


def shell_html(runner: Any = None) -> str:
    """
    The page. With a runner, the floor and the three panes are filled from
    what it published; without one (a test reading the template) they are
    left empty for the page to fill.
    """
    page = _read("live.html").replace("<!--SCENARIOS-->", scenario_options(runner))
    if runner is None:
        fills = {"<!--FLOOR-->": "", "<!--DKRMM-->": ""}
    else:
        fills = {
            "<!--FLOOR-->": escape(_pane("floor", "robots_html", runner), quote=True),
            "<!--DKRMM-->": _pane("DK-RMM", "dkrmm_html", runner),
        }
    for marker, html in fills.items():
        page = page.replace(marker, html)
    if runner is not None:
        # The run the page is built for: what it treats as "this run" until a
        # reset (its feed keeps only this run's events).
        page = page.replace("/*__RUN_ID__*/null",
                            json.dumps((runner.last_frame or {}).get("run_id")), 1)
    # DK-RMM's view for that run: "four" under a study preset, null on Normal.
    # The pane's note on the view is shown from the start under a study
    # preset; on Normal it stays hidden, no part of the page's text.
    view = dk_view_of(runner)
    page = page.replace("/*__DK_VIEW__*/null", json.dumps(view), 1)
    if view == "four":
        page = page.replace('id="dk-view-note" hidden>', 'id="dk-view-note">', 1)
    return page


def _pane(title: str, build: str, runner: Any) -> str:
    """
    One pane, or what stopped it. The builder is looked up by name at the
    moment of building, so a test can break one, and its failure is caught so
    one pane that throws never takes out the page around it.
    """
    try:
        builder: Callable[[Any], str] = globals()[build]
        return builder(runner)
    except Exception:
        return failed_pane_html(title, traceback.format_exc())


# ---------------------------------------------------------------- the floor
#: Appended after the floor page's own script. It only adds; it changes nothing
#: the page already does, which is why the page needs no live/recorded branch.
LIVE_FLOOR = """
<style>
  /* Live, the floor's own header -- the run line, the six counters and the
     scrubber -- is not shown (2026-11-02): the shell above already carries
     the run, and the page follows the live tick. A saved replay keeps it. */
  body > header { display: none !important; }
</style>
<script>
"use strict";
/* The floor page plays a run out of `F`. Live, the run is not finished, so
   this polls the simulation and pushes a frame onto the same array. Scrubbing
   back through what has already happened keeps working, because by then it
   really is a recording; the only new thing is that the recording grows.

   Polled rather than pushed: the event socket says what happened, not where
   everything is, and a floor needs positions. One request every 400 ms is
   cheaper than the drawing it feeds. */
(function () {
  const EVERY = 400;
  let following = true;      // pinned to the newest frame until you scrub back
  let failures = 0;

  /* Stop the page playing itself: live there is only one thing that should
     move the view, the newest frame. `playing` and `wantedPlaying` are
     top-level `let` bindings in the page's own script, which a later classic
     script shares. */
  playing = false;
  wantedPlaying = false;
  syncButtons();
  loop();
  const play = document.getElementById("play");
  if (play) play.hidden = true;

  /* "0 ticks" is the length of a run that has not ended, and the graph's line
     weights and the cast's sent / received counts are folded out of the
     frames this page holds, which begin when it opens. The sub-line says so. */
  const sub = document.querySelector("header .sub");
  if (sub) {
    sub.textContent = sub.textContent.replace(/ · \\d+ ticks/, "")
      + " · traffic counts start when this page opens";
  }

  const note = document.createElement("span");
  note.className = "tickbox";
  note.style.color = "var(--accent)";
  note.textContent = "live";
  const controls = document.querySelector(".controls");
  if (controls) controls.appendChild(note);

  // Scrubbing or stepping means you want to look at something; stop dragging
  // the view forward until the Live button is pressed again.
  const live = document.createElement("button");
  live.textContent = "Live";
  live.addEventListener("click", () => { following = true; sync(); if (F.length) show(F.length - 1); });
  if (controls) controls.appendChild(live);
  for (const id of ["back", "fwd", "scrub"]) {
    const node = document.getElementById(id);
    if (node) node.addEventListener("click", () => { following = false; sync(); });
  }
  const scrub = document.getElementById("scrub");
  if (scrub) scrub.addEventListener("input", () => { following = false; sync(); });

  // The tick count and the speed menu are about a recording; the page header
  // (run line and counters) stays, the bar only matters once the view has
  // left the live tick.
  for (const id of ["tickbox", "speed"]) {
    const node = document.getElementById(id);
    if (node) node.hidden = true;
  }

  function sync() {
    live.hidden = following;
    note.textContent = following ? "live" : "paused · showing history";
    note.style.color = following ? "var(--accent)" : "var(--dim)";
  }

  async function poll() {
    try {
      const response = await fetch("/frame", { cache: "no-store" });
      if (!response.ok) throw new Error(String(response.status));
      const frame = await response.json();
      failures = 0;
      // A new run (a reset): the recording so far belongs to the old one.
      if (F.length && frame.run_id && F[F.length - 1].run_id
          && frame.run_id !== F[F.length - 1].run_id) {
        F.length = 0;
        following = true; sync();
        retitle(frame.run_id);
      }
      // The same tick twice is the run being paused, not a new frame.
      if (!F.length || frame.t > F[F.length - 1].t) {
        F.push(frame);
        const bar = document.getElementById("scrub");
        if (bar) bar.max = F.length - 1;
        if (following) show(F.length - 1);
      }
    } catch (error) {
      failures += 1;
      if (failures === 3) {
        note.textContent = "the server stopped answering";
        note.style.color = "#c0392b";
      }
    }
  }

  sync();

  /* The header's "seed N · preset P" was drawn from the run the page was built
     for; a reset from the API or another tab can change the seed, so it is
     redrawn from /summary for the new run. */
  async function retitle(runId) {
    try {
      const response = await fetch("/summary", { cache: "no-store" });
      if (!response.ok) return;
      const s = await response.json();
      if (s.run_id !== runId) return;          // moved on again; the next reset redraws it
      S.seed = s.seed; S.preset = s.preset;
      const line = document.querySelector("header .sub");
      if (line) {
        line.textContent = line.textContent.replace(
          /^seed \\S+ · preset \\S+/, `seed ${s.seed} · preset ${s.preset}`);
      }
    } catch (error) { /* the next frame's failures say the server went away */ }
  }

  /* `poSuspend` is what the shell calls when this pane goes behind another;
     the page defines it, and this respects it too rather than polling on
     behalf of a canvas nobody is looking at. */
  let timer = setInterval(poll, EVERY);
  const original = window.poSuspend;
  window.poSuspend = function (off) {
    if (typeof original === "function") original(off);
    playing = false;
    wantedPlaying = false;
    syncButtons();
    loop();
    clearInterval(timer);
    if (!off) { timer = setInterval(poll, EVERY); poll(); }
  };
})();
</script>
"""


def robots_html(runner) -> str:
    """The floor, the graph, the fleet and the conversation, following the run."""
    frame = runner.last_frame
    data = views.replay_data(runner.static, frame.get("summary") or {},
                             [frame.get("frame") or {}])
    page = _read("floor.html").replace(
        "/*__RUN_DATA__*/null", json.dumps(data, separators=(",", ":"), default=str))
    return page.replace("</body>", LIVE_FLOOR + "\n</body>", 1)


def frame_json(runner) -> Dict[str, Any]:
    """One tick, for the floor's poll: the published frame."""
    return dict(runner.last_frame.get("frame") or {})


# ---------------------------------------------------------------- DK-RMM
NO_MONITOR = """<div class="empty"><b>No runtime monitor is attached to this run.</b>
DK-RMM watches the event stream from outside the simulation; without it there
is nothing here to show.</div>"""


def _decided_meta(row: Dict[str, Any]) -> str:
    """Who decided a reading, when, and why (the page's `decidedMeta`)."""
    return (str(row.get("decided_by") or "")
            + (f" · {row['decided_at']}" if row.get("decided_at") else "")
            + (f" · “{row['note']}”" if row.get("note") else ""))


def gate_html(current: Any) -> str:
    """
    The gate under the reading (the source's DK-RMM page): the reading's
    status and who decided it, a `by` and a `note`, Validate / Activate /
    Dismiss, and "explain this reading" with the box its explanation opens
    in. Enabled as the page's `paintGate` enables them: Validate and Dismiss
    while the reading is undecided (or before there is one, for the server
    to answer 409), Activate once it is validated.
    """
    row = current.as_dict() if current is not None else None
    status = str(row["status"]) if row else ""
    decided = bool(row) and status != "DISCOVERED"
    off = ' disabled' if decided else ''
    activate = '' if row and status == "VALIDATED" else ' disabled'
    explain = '' if row else ' disabled'
    return (f'<div class="gate" id="dk-gate">'
            f'<span class="status {_e(status)}" id="dk-gate-status">{_e(status)}</span>'
            f'<span class="meta" id="dk-gate-meta">{_e(_decided_meta(row) if decided else "")}</span>'
            f'<input id="dk-by" value="operator" maxlength="80" aria-label="by"'
            f' title="who is answering for this" autocomplete="off" spellcheck="false">'
            f'<input id="dk-note" placeholder="why (optional)" maxlength="500" aria-label="note"'
            f' autocomplete="off">'
            f'<button id="dk-validate"{off}>Validate</button>'
            f'<button id="dk-activate"{activate}>Activate</button>'
            f'<button id="dk-dismiss"{off}>Dismiss</button>'
            f'<span class="meta last" id="dk-gate-result"></span></div>'
            f'<div><button class="linkish" id="dk-explain"{explain}>explain this reading</button></div>'
            f'<div class="explain" id="dk-explain-box"></div>')


#: The arrow each direction is drawn with (the page's `DK_ARROWS`).
DK_ARROWS = {"up": "↑", "down": "↓", "both": "↕"}  # kept for older readers


def _n(value: Any, digits: int = 2, sign: bool = False, unit: str = "") -> str:
    """A number for the pane, "n/a" for None (the page's `na`)."""
    if value is None:
        return "n/a"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "n/a"
    return f"{number:+.{digits}f}{unit}" if sign else f"{number:.{digits}f}{unit}"


def _pct(value: Any) -> str:
    """A share in [0, 1] as a percentage, "n/a" for None (the page's `pct`)."""
    return "n/a" if value is None else _n(float(value) * 100.0, 0, unit="%")


def _count(value: Any) -> str:
    return "n/a" if value is None else str(value)


def _ops_group(label: str, items: List[tuple]) -> str:
    return (f'<div class="g"><dt>{_e(label)}</dt><dd>'
            + " · ".join(f'{_e(key)} <b>{_e(text)}</b>' for key, text in items)
            + '</dd></div>')


#: DK-RMM v2's five layers, in the causal order the page draws them, each
#: with the facts its group shows: (label, key, format).
LAYER_FACTS = (
    ("decisions", (("gate rejections", "gate_rejections", "pct"),
                   ("malformed", "malformed", "pct"),
                   ("model fallbacks", "model_fallbacks", "pct"),
                   ("silent experts", "silent_experts", "count"))),
    ("coordination", (("message failures", "message_failures", "pct"),
                      ("held", "held", "count"),
                      ("unanswered", "unanswered", "pct"),
                      ("retries per task", "retries", "n2"),
                      ("undeclared links", "undeclared_links", "count"))),
    ("resources", (("dock", "dock", "pct"), ("storage", "storage", "pct"),
                   ("charge queue", "charge_queue", "count"),
                   ("routes closed", "routes_closed", "pct"),
                   ("robots blocked", "robots_blocked", "count"),
                   ("deadlocks", "deadlocks", "count"),
                   ("low battery", "low_battery", "pct"),
                   ("idle robots, work waiting", "idle_with_work", "count"))),
    ("flow", (("backlog", "backlog", "count"), ("trend /tick", "trend", "s3"),
              ("task wait p95", "task_wait_p95", "count"),
              ("oldest ready task", "oldest_ready", "count"),
              ("oldest awaiting sorting", "sorting_wait", "count"),
              ("longest in storage", "storage_dwell", "count"),
              ("oldest at the door", "dispatch_wait", "count"),
              ("task failures", "task_failures", "pct"))),
    ("service", (("overdue", "overdue", "count"),
                 ("urgent overdue", "overdue_urgent", "count"),
                 ("dock refusals", "dock_refusals", "count"),
                 ("bagged past due", "bagged_past_due", "count"))),
)


def _fact(value: Any, fmt: str) -> str:
    if value is None:
        return "n/a"
    if fmt == "pct":
        return _pct(value)
    if fmt == "n2":
        return _n(value, 2)
    if fmt == "s3":
        return _n(value, 3, sign=True)
    number = float(value)
    return str(int(number)) if number.is_integer() else _n(number, 1)


def ops_html(operations: Any) -> str:
    """
    The layers block (the page's `opsHtml`): one group per layer of the
    facility, marked when one of its evidence kinds fired, then the breadth
    of trouble over agents and robots; "n/a" where a value was not read.
    """
    ops = operations if isinstance(operations, dict) else {}
    out = []
    for layer, facts in LAYER_FACTS:
        group = ops.get(layer) or {}
        label = layer + (" ●" if group.get("active") else "")
        out.append(_ops_group(label, [(name, _fact(group.get(key), fmt))
                                      for name, key, fmt in facts]))
    breadth = ops.get("breadth") or {}
    out.append(_ops_group("breadth", [("agents in trouble", _pct(breadth.get("agents"))),
                                      ("robots in trouble", _pct(breadth.get("robots")))]))
    return "".join(out)


def _detail_title(detail: Any) -> str:
    """The detail dict as "key: value" lines (the page's `detailTitle`)."""
    if not isinstance(detail, dict) or not detail:
        return ""
    lines = []
    for key, value in detail.items():
        if isinstance(value, (dict, list, tuple)):
            text = json.dumps(value, separators=(",", ":"), default=str)
        elif isinstance(value, float):
            text = f"{value:.4g}"
        elif value is None:
            text = "n/a"
        else:
            text = str(value)
        lines.append(f"{key}: {text}")
    return "\n".join(lines)


def indicator_row_html(row: Dict[str, Any]) -> str:
    """One indicator row (the page's `indicatorRow`): v2's value against its threshold."""
    evaluable = bool(row.get("evaluable"))
    status = str(row.get("status") or "n/a")
    st = {"ok": "st-ok", "above threshold": "st-up"}.get(status, "st-na")
    score = float(row.get("score") or 0.0)
    threshold = row.get("threshold")
    basis = str(row.get("basis") or "")
    title = f"{basis}: {row.get('justification') or ''}" if basis else ""
    return (f'<tr class="indicator{"" if evaluable else " na"}">'
            f'<td class="name" title="{_e(_detail_title(row.get("detail")))}">{_e(row["name"])}</td>'
            f'<td class="kind"><span class="tag">{_e((row.get("kind") or "").replace("_", " "))}</span></td>'
            f'<td class="layer">{_e(row.get("layer") or "")}</td>'
            f'<td class="about">{_e(row["about"])}</td>'
            f'<td class="v">{_n(row.get("value"), 3)}</td>'
            f'<td class="b" title="{_e(title)}">{"-" if threshold is None else _n(threshold, 3)}'
            f'<span class="basis"> {_e(basis)}</span></td>'
            f'<td class="z">{score:.2f}×</td>'
            f'<td class="status {st}">{_e(status)}</td></tr>')


def dkrmm_html(runner, limit: int = 60) -> str:
    """
    The DK-RMM pane, built from the monitor rather than from the run: the
    state with what was observed this window beside it, its severity and
    evidence kinds, the gate on the current reading, the history strip of
    its recent readings with this run's RCTs under it (filled by the page
    from `/dkrmm/rcts`), the layers block, and DK-RMM v2's indicators, each
    with its value, threshold, exceedance and status and the monitor's own
    description. The page's `paintDkrmm`, `paintGate` and
    `paintRcts` draw the same markup.
    """
    from ..api.digest import indicator_rows, monitor_digest

    monitor = getattr(runner, "monitor", None)
    if monitor is None:
        return NO_MONITOR
    digest = monitor_digest(monitor)
    series = monitor.series(limit=limit)
    read = digest.get("tick") is not None
    # Under a study preset RECOVERY is shown as STABLE; on Normal the
    # monitor's own word. On both an RCT whose dragon-king test held is DK.
    # The page's `paintDkrmm` maps the same way.
    state = (_dk_word(runner, digest["state"], digest.get("dragon"), digest.get("warning"),
                      digest.get("rct"), digest.get("slowing"))
             if read else "warming up")
    css = state if read else "none"
    when = (f"at tick {digest['tick']} · assessment {digest['assessments']}"
            + (f" · next at {digest['next_at']}" if digest.get("next_at") else "")
            if read else f"first assessment at tick {digest.get('every') or '?'}")
    observed = str(digest.get("observed") or "") if read else ""
    kinds = ", ".join(digest.get("kinds") or []) or "none"
    if read and digest.get("enough_activity") is False:
        kinds = "window too quiet to read"
    evidence = "".join(f"<li>{_e(line)}</li>" for line in digest.get("evidence") or [])
    from ..dkrmm.criticality import csd_at, dragon_king_at, rct_at

    hist = list(getattr(monitor, "history", []) or [])
    held = {int(a.tick): dragon_king_at(a) for a in hist}
    warned = {int(a.tick): csd_at(a) for a in hist}
    tipped = {int(a.tick): rct_at(a) for a in hist}
    strip = "".join(f'<span class="s-{_e(st)}" title="tick {_e(t)}: {_e(st)}"></span>'
                    for t, st in ((t, _dk_word(runner, st, held.get(int(t), False),
                                               warned.get(int(t), False),
                                               tipped.get(int(t), False),
                                               0))
                                  for t, st in zip(series.get("ticks") or [],
                                                   series.get("states") or [])))
    indicators = "".join(indicator_row_html(row) for row in indicator_rows(monitor))
    severity = digest.get("severity")
    return (f'<div class="dk-head"><span class="st s-{_e(css)}" id="dk-pane-state">{_e(state)}</span>'
            f'<span class="dk-observed" id="dk-pane-observed">{_e(observed)}</span>'
            f'<span>severity <b id="dk-pane-sev">'
            f'{"-" if severity is None else f"{float(severity):.3f}"}</b></span>'
            f'<span class="dim" id="dk-pane-when">{_e(when)}</span></div>'
            f'<div class="dk-kinds">evidence kinds: <b id="dk-pane-kinds">{_e(kinds)}</b></div>'
            f'<ul class="dk-evidence" id="dk-pane-evidence">{evidence}</ul>'
            f'{gate_html(getattr(monitor, "current", None))}'
            f'<h3>History <em>one cell per assessment, oldest first</em></h3>'
            f'<div class="strip" id="dk-pane-strip">{strip}</div>'
            f'<h3>Detected RCTs <em id="dk-rcts-n">this run</em></h3>'
            f'<div id="dk-rcts"></div>'
            f'<h3>Layers <em>this window, from decisions to service; ● marks a layer with evidence</em></h3>'
            f'<dl class="dk-ops" id="dk-pane-ops">{ops_html(digest.get("operations"))}</dl>'
            f'<h3>Backlog by zone <em>every tick of this run, from the building '
            f'(GET /zones); the dashed line is the scenario\'s fault</em></h3>'
            f'<div class="zones" id="dk-zones"></div>'
            f'<div class="zones-key" id="dk-zones-key"></div>'
            f'<div class="zones-flow" id="dk-zones-flow"></div>'
            f'<h3>The indicators <em>this window against its threshold (semantic, calibrated or provisional); above 1× fires</em></h3>'
            f'<table class="indicators" id="dk-pane-table"><tbody id="dk-pane-indicators">{indicators}'
            f'</tbody></table>'
            f'<div class="dk-stale" id="dk-pane-stale" hidden></div>')


# ------------------------------------------------- the trajectory, RCT log
def _fill(name: str, marker: str, data: Any) -> str:
    return _read(name).replace(
        marker, json.dumps(data, separators=(",", ":"), default=str))


def trajectory_html(runner, limit: int = 9000) -> str:
    """
    The newest rows of the live run the event logger holds, in order, on the
    source's trajectory page, which then follows the run from
    `/ui/trajectory/tail`. Only the live run: there is no store of finished
    runs to read another from.
    """
    return _fill("trajectory.html", "/*__TRAJECTORY_DATA__*/null",
                 views.trajectory_data(runner, limit))


def rcts_html() -> str:
    """The RCT log page; it reads `/dkrmm/rct-log` and polls it itself."""
    return _read("rcts.html")


# --------------------------------------------------------- a failed pane
#: A pane that failed to build, shown in place of the pane. The same
#: information as the server's log, where the failure happened.
FAILED_PANE = """<div class="failed">
<h2>The {title} view could not be built</h2>
<p>The rest of the run is unaffected and still going. This is the exception
that stopped this pane from rendering; the same traceback is in the server's
console.</p>
<pre>{detail}</pre>
</div>"""


def failed_pane_html(title: str, detail: str) -> str:
    """The failed-pane fragment, with the traceback escaped into it."""
    return FAILED_PANE.format(title=escape(title), detail=escape(detail))


#: A page that failed to build, shown in place of the four words a browser
#: puts on the screen when its source returns a 500.
PANE_ERROR = """<!doctype html>
<meta charset="utf-8">
<title>{title} could not be built</title>
<style>
 body{{margin:0;padding:22px;background:#f7f8fa;color:#1a1e24;
   font:14px/1.6 ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}}
 h1{{font-size:16px;margin:0 0 6px}}
 p{{margin:0 0 14px;color:#525a63;max-width:66ch}}
 pre{{background:#fff;border:1px solid #dfe3e8;border-radius:4px;padding:12px;
   overflow:auto;font:12px/1.5 ui-monospace,SFMono-Regular,Consolas,monospace;
   color:#8a1f1f;white-space:pre-wrap}}
 button{{font:inherit;padding:6px 12px;border:1px solid #dfe3e8;border-radius:4px;
   background:#fff;cursor:pointer}}
 @media (prefers-color-scheme:dark){{
   body{{background:#121519;color:#e6e9ec}} p{{color:#9aa3ac}}
   pre{{background:#1a1e24;border-color:#2a3038;color:#ff9b9b}}
   button{{background:#1a1e24;border-color:#2a3038;color:#e6e9ec}}}}
</style>
<h1>The {title} view could not be built</h1>
<p>The rest of the run is unaffected and still going. This is the exception
that stopped this page from rendering; the same traceback is in the server's
console.</p>
<pre>{detail}</pre>
<button onclick="location.reload()">Try again</button>
"""


def pane_error_html(title: str, detail: str) -> str:
    """The failed-page document, with the traceback escaped into it."""
    return PANE_ERROR.format(title=escape(title), detail=escape(detail))
