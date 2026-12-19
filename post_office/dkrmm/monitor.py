"""
DK-RMM v2: the Dragon-King Runtime Monitoring Model, watching this facility.

What it is for: to say whether the ecosystem as
a whole is having a bad minute or changing regime, early enough to be worth
saying, and to leave every decision about it to a person.

**An observer and nothing else.** It subscribes to the event log and, at each
assessment, reads the state of the building through `operations.snapshot_state`;
once per tick it also reads each robot's status, to time a block. It never
sends a message, never writes to the world, and removing it changes nothing
about a run.

**What changed in version 2** (docs/dkrmm-v2-design.md, report in
docs/dkrmm-v2-report.md):

- Evidence kinds follow the facility's failure modes, in five layers
  (decisions, coordination, resources, flow, service), and each raw event
  feeds one indicator only (`indicators.OWNERSHIP`).
- Every indicator is compared with a threshold whose value is justified
  (`thresholds.py`): the facility's own limits where it has them, the Normal
  calibration runs where it does not. There is no rolling baseline to learn a
  lasting failure as normal; the structural reference, the one learned shape,
  learns only from STABLE windows.
- The breadth of trouble counts robots as well as agents, and is a condition
  of the RCT rule rather than an evidence kind, because it re-reads events
  other kinds already own.
- The states read layers: instability is evidence confirmed in two layers,
  or one kind that persists. The RCT state is set by the criticality stages
  below, not by the evidence layers.
- Criticality (`criticality.py`): every
  assessment also carries `dk`, the three stages of the original theories
  on the three dimensions of the ecosystem (service, productive capacity,
  infrastructure). *CSD*: critical slowing down, a Kendall-tau trend in the
  variance and lag-1 autocorrelation of a dimension's signal. *RCT*: a
  persistent departure of a dimension from its healthy regime (warned,
  unwarned or not assessable; a regime shift only where an experiment shows
  it), warned when a CSD came before it. CSD is the evidence state
  UNSTABLE (2026-12-17). *DK*: the DK-test of the dimensions' open events
  against the population of ordinary events, collective on two dimensions,
  during an RCT. An RCT sets the state RCT; the frozen references are
  `criticality_reference.json`; without them `dk` says so.
- Phase 2, context (`context.py`, 28 October 2026): every indicator is also
  read as a z-score against a frozen baseline of healthy runs at the same
  demand, ordinary or anomalous. In the default mode, "report", this is shown
  on every reading and changes nothing in the verdict; in "verdict" a kind
  with only contextual evidence raises the state to DEVIATING and no further,
  and never enters the severity.

**Discovery, then a person, then action**, as before: every assessment is
DISCOVERED and means nothing until a person validates or dismisses it.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any, Deque, Dict, List, Optional, Tuple

from . import thresholds as T
from .indicators import (CONSULT_TYPES, EXCLUDED_TOPICS,
                         INDICATOR_NAMES, KIND_NAMES, KINDS, LAYERS, MEMBERS,
                         OPERATIONAL_KINDS, REQUEST_TYPES, STAGE_ZONES, STAGES,
                         WORK_CHAIN_AGENTS, WORK_CHAIN_STAGE, BehaviouralIndicators,
                         compute_indicators, is_work, slope, stage_of,
                         weighted_jaccard)
from .context import ContextModel
from .criticality import NAMES, Criticality
from .criticality import load_reference as load_criticality_reference
from .regimes import (REGIME_EXPLANATION, blend, load_workless_reference,
                      mean_shares)
from .regimes import divergence as regime_divergence
from .integrity import CHECKED, ClaimCheck, check_claim
from .context import plain as context_plain
from .operations import energy_model, errand_need, snapshot_state
from .states import ESCALATED, DiscoveryStatus, OperationalState

EVERY = T.EVERY
WINDOW = T.WINDOW
#: Kept under its earlier name for the readers that import it: the
#: number of windows the structural reference is drawn from.
BASELINE = T.REFERENCE_WINDOWS
HISTORY = 400

EVIDENCE: Dict[str, Tuple[str, ...]] = dict(MEMBERS)
BEHAVIOURAL_KINDS: Tuple[str, ...] = tuple(k for k in KIND_NAMES if k not in OPERATIONAL_KINDS)


def score(name: str, value: float, thresholds: Dict[str, T.Threshold]) -> float:
    """
    Exceedance, the indicator's part of the severity: value / threshold,
    capped at SEVERITY_CAP, so 1 is the threshold itself. A share whose
    threshold is 0 (Normal never shows any) scores 1 + (cap - 1) x share
    once it is above 0: just over 1 for a trace, the cap for a total failure.
    """
    th = thresholds.get(name)
    if th is None:
        return 0.0
    value = float(value)
    if th.value <= 0:
        if value <= 0:
            return 0.0
        return min(T.SEVERITY_CAP, 1.0 + (T.SEVERITY_CAP - 1.0) * min(1.0, value))
    return max(0.0, min(T.SEVERITY_CAP, value / float(th.value)))


def deviates(name: str, value: float, thresholds: Dict[str, T.Threshold]) -> str:
    """"up" when the value is strictly above its threshold, else "none"."""
    th = thresholds.get(name)
    if th is None:
        return "none"
    return "up" if float(value) > float(th.value) else "none"


def layers_of(kinds: List[str]) -> List[str]:
    """The layers the kinds belong to, in the causal order."""
    return sorted({KINDS[k]["layer"] for k in kinds}, key=LAYERS.index)


def classify(kinds: List[str], confirmed: List[str], streaks: Dict[str, int]
             ) -> Tuple[OperationalState, List[str]]:
    """
    The evidence states of DK-RMM v2, from the most serious down. Pure.

    - UNSTABLE: confirmed kinds in at least UNSTABLE_LAYERS layers, or one
      kind active for PERSISTENT readings running.
    - DEVIATING: any active kind.
    - STABLE otherwise. (RECOVERY, the way out of an escalated state, and RCT,
      a persistent departure found by `criticality.py`, are the monitor's to set.)

    `streaks` maps each kind to the consecutive readings it has been active,
    this one included. Returns the state and the evidence lines it adds.
    """
    confirmed_layers = layers_of(confirmed)
    persistent = [k for k in KIND_NAMES if streaks.get(k, 0) >= T.PERSISTENT]
    if len(confirmed_layers) >= T.UNSTABLE_LAYERS:
        return OperationalState.UNSTABLE, [
            f"confirmed evidence in {len(confirmed_layers)} layers "
            f"({', '.join(confirmed_layers)})"]
    if persistent:
        return OperationalState.UNSTABLE, [
            f"the same evidence for {T.PERSISTENT} readings or more: {', '.join(persistent)}"]
    if kinds:
        return OperationalState.DEVIATING, []
    return OperationalState.STABLE, []


@dataclass
class _Streak:
    ticks: int = 0
    blocked_by: Optional[str] = None


@dataclass
class Assessment:
    """One reading: the state, why, and everything it was read from."""

    tick: int = 0
    state: OperationalState = OperationalState.STABLE
    previous: Optional[OperationalState] = None
    status: DiscoveryStatus = DiscoveryStatus.DISCOVERED
    indicators: BehaviouralIndicators = field(default_factory=BehaviouralIndicators)
    #: Each indicator's exceedance, value / threshold (capped). Under `z` too,
    #: the name earlier readers look for.
    scores: Dict[str, float] = field(default_factory=dict)
    evidence: List[str] = field(default_factory=list)
    kinds: List[str] = field(default_factory=list)
    layers: List[str] = field(default_factory=list)
    confirmed: List[str] = field(default_factory=list)
    severity: float = 0.0
    breadth: float = 0.0
    enough_activity: bool = True
    evaluable: Dict[str, bool] = field(default_factory=dict)
    deviation: Dict[str, str] = field(default_factory=dict)
    in_evidence: Dict[str, Optional[str]] = field(default_factory=dict)
    thresholds: Dict[str, float] = field(default_factory=dict)
    not_evaluated: List[str] = field(default_factory=list)
    snapshot: Dict[str, Any] = field(default_factory=dict)
    #: Phase 2: every indicator against the frozen healthy baseline at the
    #: same demand (`context.py`): z, z*, ordinary or anomalous. Feeds the
    #: verdict only when the monitor's context mode is "verdict".
    context: Dict[str, Any] = field(default_factory=dict)
    #: Zone-down alarms open at this reading (option C, 2026-10-29): a stage
    #: of the line with no output for STOP_TICKS while parcels wait. Reported
    #: to the operator with the reading; outside the state rules, the severity
    #: and the DK and CSD tests, which they never change.
    zone_alarms: List[Dict[str, Any]] = field(default_factory=list)
    #: Functional loss (P3, 2026-10-29): how much of the fleet's demanded
    #: capacity the facility is not giving at this reading (`capacity_loss`
    #: and its counts), and the stages stopped. A measurement reported beside
    #: the state, as a magnitude; read by no state rule, nor by the severity
    #: or the DK and CSD tests.
    functional_loss: Dict[str, Any] = field(default_factory=dict)
    #: Indicators whose value was computed and reported but not admitted as
    #: evidence at this reading, with the reason (2026-10-29 corrections):
    #: `graph_divergence` while no task has been open for a whole window.
    gated: Dict[str, str] = field(default_factory=dict)
    #: `graph_divergence` recorded in full (2026-10-30, the two communication
    #: regimes, `regimes.py`), whether or not it was admitted as evidence:
    #: `actual` (the window against the active-work reference, the value in
    #: `indicators`), `mixed` (the window against the regime-matched blend of
    #: the active and the frozen workless reference), `workless_share` (h,
    #: the share of the window's messages sent on workless ticks), `eligible`
    #: (admitted as evidence) and `explanation` (why not, when it was not).
    divergence: Dict[str, Any] = field(default_factory=dict)
    #: Criticality (`criticality.py`): the three dimension signals and, per
    #: dimension and for the ecosystem, CSD, RCT and DK at this reading. Its
    #: RCT sets the state RCT; nothing else in the verdict reads it.
    dk: Dict[str, Any] = field(default_factory=dict)
    decided_by: str = ""
    decided_at: str = ""
    note: str = ""

    @property
    def z(self) -> Dict[str, float]:
        return self.scores

    def as_dict(self) -> Dict[str, Any]:
        scores = {k: round(v, 3) for k, v in self.scores.items()}
        return {
            "version": "v2",
            "tick": self.tick,
            "state": self.state.value,
            "previous": self.previous.value if self.previous else None,
            "status": self.status.value,
            "indicators": self.indicators.as_dict(),
            "scores": scores,
            "z": scores,
            "evidence": list(self.evidence),
            "kinds": list(self.kinds),
            "layers": list(self.layers),
            "confirmed": list(self.confirmed),
            "severity": round(self.severity, 4),
            "breadth": round(self.breadth, 4),
            "enough_activity": self.enough_activity,
            "evaluable": dict(self.evaluable),
            "deviation": dict(self.deviation),
            "in_evidence": dict(self.in_evidence),
            "thresholds": dict(self.thresholds),
            "baseline": {},
            "not_evaluated": list(self.not_evaluated),
            "snapshot": _plain(self.snapshot),
            "context": context_plain(self.context) if self.context else {},
            "zone_alarms": [dict(a) for a in self.zone_alarms],
            "functional_loss": _plain(self.functional_loss),
            "gated": dict(self.gated),
            "divergence": _plain(self.divergence),
            "dk": _plain(self.dk),
            "decided_by": self.decided_by,
            "decided_at": self.decided_at,
            "note": self.note,
        }


def _plain(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, float):
        return round(value, 4)
    return value


def functional_loss(memory: Dict[str, Any]) -> Dict[str, Any]:
    """
    The functional loss at a reading, from the monitor's memory: the share of
    demanded robot capacity not given (`capacity_loss`), its counts, and the
    stages of the line stopped, with one line for the operator. None as the
    value before it can be read.
    """
    detail = memory.get("capacity_detail") or {}
    value = memory.get("capacity_loss")
    demand, productive = detail.get("demand"), detail.get("productive")
    stopped = list(memory.get("stages_stopped") or [])
    if value is None:
        text = "productive capacity: not read yet"
    elif not demand:
        text = "productive capacity lost: 0% (no transport demand waiting)"
    else:
        given = min(int(productive or 0), int(demand))
        text = (f"productive capacity lost: {value:.0%} "
                f"({given} of {demand} robot(s) demanded working or charging)")
    if stopped:
        text += "; stages stopped: " + ", ".join(stopped)
    return {"value": None if value is None else round(float(value), 4),
            "demand": demand, "productive": productive, "fleet": detail.get("fleet"),
            "idle": list(detail.get("idle") or []), "stopped_stages": stopped, "text": text}


class DKRMM:
    """The monitor, version 2. Built beside an ecosystem, never inside one."""

    def __init__(self, eco, every: int = EVERY, window: int = WINDOW,
                 baseline: int = T.REFERENCE_WINDOWS,
                 thresholds: Optional[Dict[str, T.Threshold]] = None,
                 context_mode: Optional[str] = None,
                 context_baseline: Optional[Dict[str, Any]] = None,
                 workless_reference: Optional[Dict[str, Any]] = None,
                 criticality_reference: Optional[Dict[str, Any]] = None) -> None:
        self._eco = eco
        self.every = int(every)
        self.window = int(window)
        #: Windows in the structural reference (the `baseline` argument: the
        #: one learned shape v2 has).
        self.baseline = int(baseline)
        self.thresholds: Dict[str, T.Threshold] = dict(
            T.THRESHOLDS if thresholds is None else thresholds)

        self._events: Deque[Any] = deque(maxlen=20000)
        self._created: Dict[str, int] = {}
        #: Requests awaiting or given a reply: id -> [tick, type, reply_tick].
        self._requests: Dict[str, List[Any]] = {}
        self.reply_latencies: Dict[str, List[int]] = {}
        self.request_counts: Dict[str, List[int]] = {}       # type -> [issued, answered]
        self._streaks: Dict[str, _Streak] = {}
        self._backlog: Deque[Tuple[int, float]] = deque(maxlen=T.TREND_READINGS)
        #: Per stage of the parcel line, when each parcel standing there was
        #: first seen there (continuously): the source of the stage ages.
        self._stage_seen: Dict[str, Dict[str, int]] = {}
        self._stage_last: Optional[int] = None
        self._reference: Deque[Dict[str, float]] = deque(maxlen=self.baseline)
        self._last_kinds: List[str] = []
        self._last_context_only = False
        self._kind_streak: Dict[str, int] = {k: 0 for k in KIND_NAMES}
        self._last_at = -1
        #: Sub-agent answers checked against the facility as they were sent
        #: (`integrity.py`), the contradicted ones waiting to see whether their
        #: parent acts on them, and each source's run of contradicted readings.
        self._claims: Deque[ClaimCheck] = deque(maxlen=20000)
        self._open_claims: Dict[Tuple[str, str], ClaimCheck] = {}
        #: The questions put to the checked sub-agents (`SUBTASK_REQUEST`
        #: content by message id), until answered: an answer is checked
        #: against the question it replies to. Bounded.
        self._questions: Dict[str, Dict[str, Any]] = {}
        self._source_streak: Dict[str, int] = {}
        #: Work stoppage: the last tick each work-chain agent (and robot)
        #: worked, and each stage of the line had output; None until the
        #: first assessment starts the clocks.
        self._work_last: Dict[str, int] = {}
        self._stage_out: Dict[str, Optional[int]] = {s: None for s in STAGES}
        #: Hollow activity: tasks SUB-DEADLINE reported at risk, first report
        #: tick, until they start.
        self._flagged: Dict[str, int] = {}
        #: Energy and progress (2026-10-29): the fleet's mean battery at each
        #: reading, the transport starts whose robot could not afford the
        #: errand, and the tick of every output of the line.
        self._last_level: Dict[str, float] = {}
        self._low_drain: Deque[Tuple[int, float]] = deque(maxlen=20000)
        self._unsafe: Deque[Dict[str, Any]] = deque(maxlen=2000)
        self._outputs: Deque[int] = deque(maxlen=20000)
        #: Productive capacity (2026-10-29): the last tick each robot moved on
        #: a pickup or drop leg, picked or delivered, and the last tick its
        #: battery rose; and where it stood at the last tick.
        self._productive: Dict[str, int] = {}
        self._restored: Dict[str, int] = {}
        self._last_pos: Dict[str, Any] = {}
        #: Work available (2026-10-29 corrections), sampled every tick from the
        #: facility: the last tick any task was open, and for each stage of
        #: the line the first tick of the current unbroken stretch in which it
        #: had input waiting (None: none waiting now). `_inputs_read` is False
        #: until the facility could be read.
        self._last_work: Optional[int] = None
        self._input_since: Dict[str, Optional[int]] = {s: None for s in STAGES}
        self._inputs_read = False
        #: Actionable work of each work-chain agent and robot (2026-10-30,
        #: `silent_work_agents`): the first tick of its current unbroken
        #: stretch with work it is expected to do; absent while it has none.
        self._expect_since: Dict[str, int] = {}
        #: The communication regime of each recent tick (2026-10-30,
        #: `regimes.py`): True when no task was open and no stage had input
        #: waiting. Bounded to the ticks a window can reach.
        self._workless_at: Dict[int, bool] = {}
        #: The frozen workless reference (`workless_reference.json`), read
        #: once and never updated; None: no regime check is made.
        ref = workless_reference if workless_reference is not None else load_workless_reference()
        self._workless_ref: Optional[Dict[str, Any]] = ref if (ref and ref.get("shares")) else None
        #: The last tick each robot moved toward a charge point it could reach
        #: (`capacity_loss`: restoring capacity), and the facility's cost model.
        self._charge_trip: Dict[str, int] = {}
        self._model: Optional[Dict[str, float]] = None
        #: Zone-down alarms: open ones by stage, and every one raised.
        self._alarms: Dict[str, Dict[str, Any]] = {}
        self.alarm_log: List[Dict[str, Any]] = []
        self.history: List[Assessment] = []
        self.current: Optional[Assessment] = None
        self._unsubscribe = None
        #: Phase 2, context: "report" (default) computes and shows the
        #: z-scores and leaves the verdict as it is; "verdict" lets a
        #: context-only kind raise DEVIATING (no further); "off" computes nothing.
        self.context = ContextModel(context_baseline, context_mode)
        #: Criticality (CSD, RCT, DK on the three dimensions): not calibrated
        #: without the frozen references (`criticality_reference.json`), and
        #: `dk_error` says why.
        crit_ref = (criticality_reference if criticality_reference is not None
                    else load_criticality_reference())
        self.dk = Criticality(crit_ref)
        self.dk_error: Optional[str] = (None if self.dk.calibrated else
                                        "no frozen criticality reference (criticality_reference.json)")
        #: CSD warnings, RCTs and Dragon Kings raised in the run.
        self.dk_log: List[Dict[str, Any]] = []

    # ------------------------------------------------------------ attaching
    def attach(self) -> "DKRMM":
        self._unsubscribe = self._eco.logger.subscribe(self.observe)
        return self

    def close(self) -> None:
        if self._unsubscribe is not None:
            try:
                self._unsubscribe()
            except Exception:
                pass
            self._unsubscribe = None

    # ------------------------------------------------------------- watching
    def observe(self, event) -> None:
        """One event: keep it unless it is an experiment's annotation."""
        topic = event.topic
        if topic in EXCLUDED_TOPICS:
            return
        self._events.append(event)
        detail = event.detail or {}
        self._integrity(event)
        self._activity(event)
        if topic == "task_created":
            task_id = str(detail.get("task_id") or "")
            if task_id:
                self._created.setdefault(task_id, int(event.tick))
                if len(self._created) > 4000:
                    for key in list(self._created)[:2000]:
                        self._created.pop(key, None)
        elif topic in ("message", "subagent_message"):
            mtype = str(detail.get("message_type") or "")
            if mtype in CONSULT_TYPES:
                return
            reply_to = str(detail.get("in_reply_to") or "")
            if reply_to and reply_to in self._requests:
                row = self._requests[reply_to]
                if row[2] is None:
                    row[2] = int(event.tick)
                    self.request_counts[row[1]][1] += 1
                    lat = self.reply_latencies.setdefault(row[1], [])
                    if len(lat) < 5000:
                        lat.append(int(event.tick) - int(row[0]))
            if mtype in REQUEST_TYPES:
                mid = str(detail.get("message_id") or "")
                if mid:
                    self._requests[mid] = [int(event.tick), mtype, None]
                    self.request_counts.setdefault(mtype, [0, 0])[0] += 1

    def _activity(self, event) -> None:
        """
        Work and its absence: the last work of each work-chain agent and
        robot, the last output of each stage, and the tasks SUB-DEADLINE has
        reported at risk until they start. Reads only; never raises.
        """
        try:
            actor = str(event.actor or "")
            tick = int(event.tick)
            if is_work(event):
                self._work_last[actor] = tick
            stage = stage_of(event)
            if stage is not None:
                self._stage_out[stage] = tick
                self._outputs.append(tick)
            topic = event.topic
            detail = event.detail or {}
            if topic in ("picked", "delivered") and actor in self._streaks:
                self._productive[actor] = tick
            if topic in ("task_started", "task_completed", "task_failed", "task_cancelled"):
                self._flagged.pop(str(detail.get("task_id") or ""), None)
            if topic == "task_started" and str(detail.get("task_type") or "") == "TRANSPORT":
                self._cost_start(event, detail)
            elif topic == "subagent_message" and actor == "SUB-DEADLINE":
                content = detail.get("content")
                if isinstance(content, dict) and content.get("operation") == "overdue_report":
                    for row in content.get("overdue") or ():
                        task_id = str((row or {}).get("task_id") or "")
                        if task_id:
                            self._flagged.setdefault(task_id, tick)
                    if len(self._flagged) > 2000:
                        for key in list(self._flagged)[:1000]:
                            self._flagged.pop(key, None)
        except Exception:
            pass  # the observer is never the reason the observed stops

    def _cost_start(self, event, detail: Dict[str, Any]) -> None:
        """
        A transport errand starting: what it needs, by the facility's own cost
        model, against the robot's battery as it starts (the walk to the
        parcel, to the anchor of its destination zone, and on to the nearest
        charge point). Unaffordable starts are kept for
        `unsafe_energy_assignments`. Reads only; never raises.
        """
        try:
            robot_id = str(detail.get("robot_id") or "")
            task = self._eco.world.tasks.get(str(detail.get("task_id") or ""))
            robot = self._eco.fleet.get(robot_id)
            if task is None or robot is None or task.destination is None:
                return
            env = self._eco.env
            parcel = env.parcels.get(task.parcel_id or "")
            if parcel is None or getattr(parcel, "position", None) is None:
                return
            model = energy_model(self._eco)
            if model is None:
                return
            need = errand_need(self._eco, model, robot, parcel.position,
                               env.anchor(task.destination))
            level = float(robot.battery_level)
            if need is not None and level < need:
                self._unsafe.append({"tick": int(event.tick), "robot": robot_id,
                                     "task": task.task_id, "battery": round(level, 1),
                                     "need": round(need, 1)})
        except Exception:
            pass

    def _integrity(self, event) -> None:
        """
        A sub-agent's answer, checked against the facility as it is sent
        (`integrity.check_claim`); and any event by which a parent acts on a
        contradicted answer it was given: a decision or a message of its own
        on the same correlation, after the answer and within REPLY_DEADLINE
        ticks. Reads only; never raises.
        """
        try:
            if self._open_claims:
                actor = str(event.actor or "")
                corr = str(event.correlation_id or "")
                tick = int(event.tick)
                claim = self._open_claims.get((actor, corr)) if corr else None
                if (claim is not None and claim.tick < tick <= claim.tick + T.REPLY_DEADLINE
                        and event.topic in ("decision", "message", "subagent_message")):
                    claim.acted = True
                    self._open_claims.pop((actor, corr), None)
                if len(self._open_claims) > 200 or claim is not None:
                    for key, c in list(self._open_claims.items()):
                        if tick - c.tick > T.REPLY_DEADLINE:
                            self._open_claims.pop(key, None)
            detail = event.detail or {}
            if (event.topic == "message"
                    and str(detail.get("message_type") or "") == "SUBTASK_REQUEST"
                    and str(event.target or "") in CHECKED
                    and isinstance(detail.get("content"), dict)):
                mid = str(detail.get("message_id") or "")
                if mid:
                    self._questions[mid] = detail["content"]
                    if len(self._questions) > 4000:
                        for key in list(self._questions)[:2000]:
                            self._questions.pop(key, None)
                return
            if event.topic != "subagent_message":
                return
            question = self._questions.pop(str(detail.get("in_reply_to") or ""), None)
            check = check_claim(event, self._eco, question)
            if check is None:
                return
            self._claims.append(check)
            if check.false and check.correlation_id and check.parent:
                self._open_claims[(check.parent, check.correlation_id)] = check
        except Exception:
            pass  # the observer is never the reason the observed stops

    def _integrity_memory(self, now: int) -> Dict[str, Any]:
        """The information-integrity indicators of the window ending at `now`."""
        lo = now - self.window
        window = [c for c in self._claims if lo <= c.tick <= now]
        false = [c for c in window if c.false]
        by_source: Dict[str, int] = {}
        for c in false:
            by_source[c.source] = by_source.get(c.source, 0) + 1
        # Persistence over non-overlapping stretches: this reading counts only
        # the answers since the previous one.
        since = now - self.every
        recent = {c.source for c in false if c.tick > since}
        for source in set(self._source_streak) | recent:
            self._source_streak[source] = (self._source_streak.get(source, 0) + 1
                                           if source in recent else 0)
        acted = [c for c in false if c.acted]
        need = T.MIN_SAMPLE
        mem: Dict[str, Any] = {
            "claim_contradiction_share": (len(false) / len(window)
                                          if len(window) >= need["claims"] else None),
            # Fewer than MIN_SAMPLE["contradictions"] contradicted answers
            # are too few to name one source: 0, not a share of one or two.
            "contradiction_source_concentration": (max(by_source.values()) / len(false)
                                                   if len(false) >= need["contradictions"]
                                                   else 0.0),
            "contradiction_persistence": float(max(self._source_streak.values(), default=0)),
            "acted_on_contradiction": float(len(acted)),
            "misinformed_agents": sorted({c.source for c in false}
                                         | {c.parent for c in acted if c.parent}),
            "claims_detail": {
                "checked": len(window), "contradicted": len(false),
                "by_source": by_source, "acted": len(acted),
                "examples": [c.as_dict() for c in false[-5:]],
            },
        }
        return mem

    def _sample_fleet(self, now: int) -> None:
        """Once per tick: how long each robot has been out of the operation
        (blocked, or flat and stranded), and by whom it is blocked."""
        try:
            robots = list(self._eco.fleet.all())
        except Exception:
            return
        for robot in robots:
            self._sample_capacity(robot, now)
            self._sample_drain(robot, now)
            s = self._streaks.setdefault(robot.robot_id, _Streak())
            status = getattr(robot.status, "value", robot.status)
            level = getattr(robot, "battery_level", None)
            if status == "WAITING" and level is not None and float(level) <= 0.0:
                # Flat: the robot parks itself WAITING at 0% and cannot move
                # until someone charges it, so it is out of the operation as
                # surely as a blocked robot. Nobody blocks it.
                s.ticks += 1
                s.blocked_by = None
            elif status == "BLOCKED":
                s.ticks += 1
                route = getattr(robot, "_route", None) or []
                try:
                    s.blocked_by = (self._eco.env.occupied_by_robot(
                        route[1], excluding=robot.robot_id) if len(route) > 1 else None)
                except Exception:
                    s.blocked_by = None
            else:
                s.ticks, s.blocked_by = 0, None

    def _sample_work(self, now: int) -> None:
        """
        Once per tick: whether any task is open, and which stages of the line
        have input waiting. Reads only; never raises.

        A stage's input is what it alone can turn into its output:
        intake, parcels on the dock nobody has looked at (ARRIVED); sorting,
        parcels booked in and not yet classified (REGISTERED); the floor, open
        transport tasks; dispatch, parcels loose at the back door (waiting,
        not bagged, not loaded). A van always stands at each bay, so a loose
        parcel at the door is always something dispatch can act on.
        """
        try:
            tasks = list(self._eco.world.tasks.open_tasks())
            parcels = list(self._eco.env.parcels.values())
        except Exception:
            self._inputs_read = False
            return
        if tasks:
            self._last_work = now
        statuses = [str(getattr(p.status, "value", p.status)) for p in parcels]
        waiting = {
            "intake": "ARRIVED" in statuses,
            "sorting": "REGISTERED" in statuses,
            "floor": any(str(getattr(t.task_type, "value", t.task_type)) == "TRANSPORT" for t in tasks),
            "dispatch": any(s == "AWAITING_DISPATCH" and not getattr(p, "loaded_on", None)
                            and not getattr(p, "bagged_in", None)
                            for s, p in zip(statuses, parcels)),
        }
        for stage in STAGES:
            if waiting.get(stage):
                if self._input_since.get(stage) is None:
                    self._input_since[stage] = now
            else:
                self._input_since[stage] = None
        self._sample_expected(now, tasks, waiting)
        self._inputs_read = True
        self._workless_at[now] = (not tasks) and not any(waiting.values())
        if len(self._workless_at) > 4 * self.window:
            for t in [t for t in self._workless_at if t < now - 2 * self.window]:
                del self._workless_at[t]

    def _sample_expected(self, now: int, tasks, waiting: Dict[str, bool]) -> None:
        """
        Which work-chain agents and robots have actionable work this tick
        (`silent_work_agents`): a crew member while its stage has input
        waiting; SUB-COLLISION while a robot is blocked; a robot while it holds
        an errand or a charge trip, or while a transport task has waited
        DEMAND_AGE ticks and it is not charging (a robot stranded flat with
        work waiting is expected to work; one with nothing to do is not).
        """
        try:
            robots = list(self._eco.fleet.all())
        except Exception:
            robots = []
        aged = any(str(getattr(t.task_type, "value", t.task_type)) == "TRANSPORT"
                   and now - int(getattr(t, "created_tick", now)) >= T.DEMAND_AGE for t in tasks)
        expected: Dict[str, bool] = {a: bool(waiting.get(stage)) for a, stage in WORK_CHAIN_STAGE.items()}
        expected["SUB-COLLISION"] = any(str(getattr(r.status, "value", r.status)) == "BLOCKED"
                                        for r in robots)
        for r in robots:
            charging = str(getattr(r.status, "value", r.status)) == "CHARGING"
            expected[r.robot_id] = bool(getattr(r, "current_task", None)) or (aged and not charging)
        for agent, has_work in expected.items():
            if has_work:
                self._expect_since.setdefault(agent, now)
            else:
                self._expect_since.pop(agent, None)

    def _work_active(self, now: int) -> bool:
        """A task was open at some tick of the window ending at `now`; True
        when the facility could not be read (nothing is gated then)."""
        if not self._inputs_read:
            return True
        return self._last_work is not None and now - self._last_work < self.window

    def _reachable_trip(self, robot) -> bool:
        """The robot is on its way to a charge point that is free or its own,
        with a path from where it stands and enough battery to walk it by the
        facility's cost model. Reads only."""
        try:
            if getattr(robot, "leg", "") != "to_charger" or robot.destination is None:
                return False
            env = self._eco.env
            station = env.station_at(robot.destination)
            if station is None or station.occupant not in (None, robot.robot_id):
                return False
            distance = env.distance(robot.current_position, robot.destination)
            if distance is None:
                return False
            if self._model is None:
                self._model = energy_model(self._eco)
            if self._model is None:
                return False
            return distance * self._model["per_cell"] <= float(robot.battery_level)
        except Exception:
            return False

    def _sample_capacity(self, robot, now: int) -> None:
        """Whether a robot gave capacity this tick: moved on the pickup or drop
        leg of an errand, or gained charge (restoring capacity). Read before
        `_sample_drain` updates the last level. Reads only; never raises."""
        try:
            rid = robot.robot_id
            pos = robot.current_position
            moved = self._last_pos.get(rid, pos) != pos
            self._last_pos[rid] = pos
            if moved and robot.current_task and getattr(robot, "leg", "") in ("to_pickup", "to_dropoff"):
                self._productive[rid] = now
            if moved and self._reachable_trip(robot):
                self._charge_trip[rid] = now
            before = self._last_level.get(rid)
            if before is not None and float(robot.battery_level) > before:
                self._restored[rid] = now
        except Exception:
            pass

    def _capacity_memory(self, now: int) -> Dict[str, Any]:
        """
        `capacity_loss` at `now`: the share of the fleet's demanded capacity
        not given. Demand is the transport tasks open DEMAND_AGE ticks or more,
        at most the fleet; a robot is productive if in the window it moved on
        a pickup or drop leg, picked, delivered, or gained charge. None before
        a full window or when the fleet or tasks cannot be read.
        """
        try:
            fleet = [r.robot_id for r in self._eco.fleet.all()]
            open_tasks = list(self._eco.world.tasks.open_tasks())
        except Exception:
            return {"capacity_loss": None, "capacity_detail": {}}
        transport = [t for t in open_tasks
                     if str(getattr(t.task_type, "value", t.task_type)) == "TRANSPORT"]
        aged = sum(1 for t in transport if now - int(t.created_tick) >= T.DEMAND_AGE)
        demand = min(len(fleet), aged)
        lo = now - self.window
        working = [r for r in fleet if self._productive.get(r, -10 ** 9) > lo]
        # Restoring: gained charge, or walked toward a charge point it can reach
        # on what it has (2026-10-29 correction: a robot on its way to charge
        # is maintaining capacity, not losing it).
        restoring = [r for r in fleet if r not in working
                     and (self._restored.get(r, -10 ** 9) > lo or self._charge_trip.get(r, -10 ** 9) > lo)]
        to_charger = [r for r in restoring if self._charge_trip.get(r, -10 ** 9) > lo
                      and self._restored.get(r, -10 ** 9) <= lo]
        productive = len(working) + len(restoring)
        if now < self.window or not fleet:
            loss = None
        else:
            # Rounded: 1 - 4/5 is 0.19999999999999996 in floating point.
            loss = round(1.0 - min(1.0, productive / demand), 4) if demand > 0 else 0.0
        return {"capacity_loss": loss,
                "capacity_detail": {"fleet": len(fleet), "open_transport": len(transport),
                                    "demand": demand, "productive": productive,
                                    "working": sorted(working), "restoring": sorted(restoring),
                                    "to_charger": sorted(to_charger),
                                    "idle": sorted(set(fleet) - set(working) - set(restoring)),
                                    "demand_age": T.DEMAND_AGE, "window": self.window}}

    def _sample_drain(self, robot, now: int) -> None:
        """Charge a robot at or below its low-battery level spent since the
        last tick, while not charging: for `battery_drain_rate`."""
        try:
            level = float(robot.battery_level)
            before = self._last_level.get(robot.robot_id)
            self._last_level[robot.robot_id] = level
            status = str(getattr(robot.status, "value", robot.status))
            if (before is not None and level < before and status != "CHARGING"
                    and level <= float(getattr(robot, "low_battery", 25.0))):
                self._low_drain.append((now, before - level))
        except Exception:
            pass

    def tick(self, now: Optional[int] = None) -> Optional[Assessment]:
        now = int(self._eco.world.tick if now is None else now)
        self._sample_work(now)
        self._sample_fleet(now)
        if self._last_at >= 0 and now - self._last_at < self.every:
            return None
        self._last_at = now
        return self.assess(now)

    # ------------------------------------------------------------ assessing
    def _window(self, now: int) -> List[Any]:
        floor = now - self.window
        return [e for e in self._events if floor <= int(e.tick) <= now]

    def _memory(self, now: int, snapshot: Dict[str, Any]) -> Dict[str, Any]:
        mem: Dict[str, Any] = {}
        # Unanswered requests: those issued in the window that ended a reply
        # deadline ago, not answered within the deadline.
        deadline = T.REPLY_DEADLINE
        lo, hi = now - self.window - deadline, now - deadline
        issued = unanswered = 0
        by_type: Dict[str, List[int]] = {}
        for mid, (sent, mtype, replied) in list(self._requests.items()):
            if sent < lo - 4 * self.window:
                self._requests.pop(mid, None)
                continue
            if not (lo < sent <= hi):
                continue
            issued += 1
            late = replied is None or replied - sent > deadline
            unanswered += int(late)
            row = by_type.setdefault(mtype, [0, 0])
            row[0] += 1
            row[1] += int(late)
        mem["requests_detail"] = {"issued": issued, "unanswered": unanswered,
                                  "deadline": deadline, "by_type": by_type}
        mem["unanswered_request_share"] = (
            unanswered / issued if issued >= T.MIN_SAMPLE["messages"] else None)

        backlog = snapshot.get("backlog")
        if backlog is not None:
            self._backlog.append((now, float(backlog)))
        mem["backlog_points"] = [list(p) for p in self._backlog]
        mem["backlog_trend"] = (slope(list(self._backlog))
                                if len(self._backlog) >= T.TREND_READINGS else None)

        blocked = {rid: s for rid, s in self._streaks.items() if s.ticks >= T.BLOCK_TICKS}
        mem["robots_blocked_long"] = float(len(blocked)) if self._streaks else None
        pairs = {tuple(sorted((a, s.blocked_by))) for a, s in blocked.items()
                 if s.blocked_by in blocked and blocked[s.blocked_by].blocked_by == a}
        mem["deadlock_pairs"] = float(len(pairs)) if self._streaks else None
        mem["robots_in_block"] = sorted(blocked)
        mem["fleet_size"] = len(self._streaks)
        mem.update(self._integrity_memory(now))

        # Stage ages: how long the oldest parcel at each stage of the line has
        # stood there. A parcel's entry is its own stamp for that status when
        # the stamp is no earlier than the monitor's last look without it
        # there, otherwise the monitor's first sighting; it is forgotten as
        # soon as the parcel leaves the stage, so a re-entry starts again.
        stages = snapshot.get("stages")
        names = {"sorting": "sorting_wait_oldest", "storage": "storage_dwell_oldest",
                 "dispatch": "dispatch_wait_oldest"}
        counts: Dict[str, int] = {}
        for stage, name in names.items():
            present = None if stages is None else stages.get(stage)
            if present is None:
                mem[name] = None
                continue
            seen = self._stage_seen.get(stage, {})
            last = self._stage_last
            kept: Dict[str, int] = {}
            for pid, stamp in present.items():
                if pid in seen:
                    kept[pid] = seen[pid]
                elif stamp is not None and (last is None or stamp > last) and stamp <= now:
                    kept[pid] = int(stamp)
                else:
                    kept[pid] = now
            self._stage_seen[stage] = kept
            counts[stage] = len(kept)
            mem[name] = float(max((now - t for t in kept.values()), default=0))
        if stages is not None:
            self._stage_last = now
        mem["stage_counts"] = counts
        mem["window_full"] = now >= self.window
        mem.update(self._stoppage_memory(now, backlog))

        # Charge spent below the low-battery level, per tick of the window;
        # and the line's progress against the Normal median for the span,
        # while ready tasks wait.
        spent = sum(a for t, a in self._low_drain if now - self.window < t <= now)
        mem["battery_drain_rate"] = (spent / float(self.window)) if now >= self.window else None
        ready = (snapshot.get("ready_tasks") or {}).get("count")
        outputs = int(mem.get("progress_outputs") or 0)
        reference = float(T.PROGRESS_REFERENCE or 0.0)
        if reference <= 0 or now < T.PROGRESS_SPAN or ready is None:
            mem["progress_deficit"] = None
        else:
            mem["progress_deficit"] = (max(0.0, 1.0 - outputs / reference)
                                       if int(ready) > 0 else 0.0)
        mem["progress_detail"] = {"outputs": outputs, "span": T.PROGRESS_SPAN,
                                  "reference": reference, "ready_tasks": ready}
        mem.update(self._capacity_memory(now))
        return mem

    def _work_chain(self) -> List[str]:
        """The work-chain agents present in the roster, and the robots."""
        try:
            roster = set(str(k) for k in self._eco.agents.keys())
        except Exception:
            roster = set(self._work_last)
        agents = [a for a in WORK_CHAIN_AGENTS if a in roster]
        return agents + sorted(self._streaks)

    def _stoppage_memory(self, now: int, backlog: Optional[float]) -> Dict[str, Any]:
        """
        Work stoppage and the unheeded overdue tasks, at `now`. A stage or an
        agent that has not worked since the monitor started counts from the
        first assessment. With no parcels in the building nothing is stopped:
        an empty line has no work to do.
        """
        for stage in STAGES:
            if self._stage_out[stage] is None:
                self._stage_out[stage] = now
        chain = self._work_chain()
        for agent in chain:
            self._work_last.setdefault(agent, now)
        waiting = backlog is not None and float(backlog) > 0
        ages = {s: now - int(self._stage_out[s]) for s in STAGES}
        if self._inputs_read:
            # 2026-10-29 correction: a stage is stopped when it has had input
            # waiting, unbroken, for STOP_TICKS and has made no output in that
            # time; a stage with nothing to do is idle, not stopped.
            stopped = [s for s in STAGES
                       if self._input_since.get(s) is not None
                       and now - int(self._input_since[s]) >= T.STOP_TICKS
                       and ages[s] >= T.STOP_TICKS]
        else:
            # The facility could not be read: the parcels in the building stand
            # in for the stage's input, as before the correction.
            stopped = [s for s in STAGES if waiting and ages[s] >= T.STOP_TICKS]
        if self._inputs_read:
            # 2026-10-30 correction: silent only with actionable work, unbroken,
            # for STOP_TICKS and no work in that time; an agent with nothing to
            # do is idle, not silent.
            silent = [a for a in chain
                      if a in self._expect_since
                      and now - int(self._expect_since[a]) >= T.STOP_TICKS
                      and now - self._work_last.get(a, now) >= T.STOP_TICKS]
        else:
            # The facility could not be read: parcels in the building stand in
            # for the agent's work, as before the correction.
            silent = [a for a in chain if waiting and now - self._work_last.get(a, now) >= T.STOP_TICKS]
        unheeded = sorted(t for t, first in self._flagged.items() if now - first >= T.HEED_TICKS)
        unsafe = [u for u in self._unsafe if now - self.window <= u["tick"] <= now]
        outputs = sum(1 for t in self._outputs if now - T.PROGRESS_SPAN < t <= now)
        return {
            "stopped_stages": (float(len(stopped)) if (backlog is not None or self._inputs_read)
                               else None),
            "stages_stopped": stopped,
            "stage_ages": ages,
            "stage_input_since": (dict(self._input_since) if self._inputs_read else None),
            "silent_work_agents": ((len(silent) / len(chain))
                                   if (chain and (backlog is not None or self._inputs_read)) else None),
            "silent_work_list": silent,
            "unheeded_overdue_tasks": float(len(unheeded)),
            "unheeded_list": unheeded[:12],
            "unsafe_energy_assignments": float(len(unsafe)) if now >= self.window else None,
            "unsafe_list": unsafe[-5:],
            "progress_outputs": outputs,
        }

    def _zone_alarms(self, now: int, memory: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Option C: a zone-down alarm for each stage that has stopped, raised at
        the first reading it is stopped and closed at the first reading it is
        not. Outside the state machine: no state, severity or test reads it.
        """
        stopped = set(memory.get("stages_stopped") or [])
        ages = memory.get("stage_ages") or {}
        for stage in list(self._alarms):
            if stage not in stopped:
                alarm = self._alarms.pop(stage)
                alarm["cleared_at"] = now
        for stage in STAGES:
            if stage in stopped and stage not in self._alarms:
                since = now - int(ages.get(stage, 0))
                alarm = {"zone": STAGE_ZONES[stage], "stage": stage, "since": since,
                         "raised_at": now, "cleared_at": None,
                         "text": f"Zone down: {STAGE_ZONES[stage]}, no output since tick {since}"}
                self._alarms[stage] = alarm
                self.alarm_log.append(alarm)
        return [dict(self._alarms[s]) for s in STAGES if s in self._alarms]

    def _regime_split(self, events, now: int) -> Optional[Dict[str, Any]]:
        """The window's messages by communication regime: h, the share sent
        on workless ticks, and the edge shares of those sent on active ticks
        (None when fewer than MIN_SAMPLE['messages']). None when the regime
        of the window's ticks could not be read."""
        if not self._inputs_read:
            return None
        active: Dict[str, int] = {}
        workless = total = 0
        for e in events:
            if e.topic not in ("message", "subagent_message"):
                continue
            if str((e.detail or {}).get("message_type") or "") in CONSULT_TYPES:
                continue
            if not (e.actor and e.target):
                continue
            total += 1
            if self._workless_at.get(int(e.tick), False):
                workless += 1
            else:
                edge = f"{e.actor}>{e.target}"
                active[edge] = active.get(edge, 0) + 1
        n_active = total - workless
        return {"h": (workless / total) if total else 0.0,
                "messages": total,
                "active_shares": ({k: v / n_active for k, v in active.items()}
                                  if n_active >= T.MIN_SAMPLE["messages"] else None)}

    def _divergence_record(self, actual: Optional[float], shares: Dict[str, float],
                           split: Optional[Dict[str, Any]],
                           gate: Optional[str]) -> Dict[str, Any]:
        """`graph_divergence` in full: the actual value, the comparison with
        the regime-matched blend, whether it is admitted as evidence, and why
        not. Reads only; the reference is the frozen one."""
        ref = self._workless_ref
        rec: Dict[str, Any] = {
            "actual": actual, "mixed": None,
            "workless_share": None if split is None else round(split["h"], 4),
            "eligible": False, "explanation": None,
            "workless_reference": (ref.get("basis", {}).get("id") if ref else None)}
        if actual is None:
            rec["explanation"] = "not evaluable"
            return rec
        if split is not None and ref is not None and len(self._reference) >= T.REFERENCE_MIN:
            h = float(split["h"])
            rec["mixed"] = (actual if h <= 0.0 else
                            regime_divergence(shares, blend(mean_shares(self._reference),
                                                            ref["shares"], h)))
        if gate is not None:
            rec["explanation"] = gate
            return rec
        th = self.thresholds.get("graph_divergence")
        limit = th.value if th is not None else None
        if limit is not None and actual > limit and rec["mixed"] is not None and rec["mixed"] <= limit:
            rec["explanation"] = REGIME_EXPLANATION
            return rec
        rec["eligible"] = True
        return rec

    def _dk_at(self, now: int, snapshot: Dict[str, Any], values: Dict[str, float],
               unstable: bool = False) -> Dict[str, Any]:
        """CSD, RCT and DK on the three dimensions at this reading; reads only, never raises.
        `unstable`: the evidence state is UNSTABLE, CSD's second trigger."""
        try:
            r = self.dk.read(now, snapshot, values, unstable=unstable)
        except Exception as exc:
            return {"available": False, "error": f"{type(exc).__name__}: {exc}"}
        if not r["available"]:
            r["error"] = self.dk_error
        for d, row in r["dimensions"].items():
            if (row.get("csd") or {}).get("raised"):
                self.dk_log.append({"tick": now, "kind": "csd", "dimension": d})
            if (row.get("rct") or {}).get("started"):
                self.dk_log.append({"tick": now, "kind": "rct", "dimension": d,
                                    "start": row["rct"].get("start"),
                                    "warned": row["rct"].get("warned"),
                                    "warning": row["rct"].get("warning"),
                                    "lead": row["rct"].get("lead")})
        if r.get("dragon_king_declared"):
            self.dk_log.append({"tick": now, "kind": "dragon_king", "dimensions": list(r["dk_dimensions"]),
                                "warned": r.get("warned")})
        if len(self.dk_log) > 500:
            del self.dk_log[:len(self.dk_log) - 500]
        return r

    def _divergence(self, shares: Dict[str, float], attempted: int) -> Optional[float]:
        if len(self._reference) < T.REFERENCE_MIN or attempted < T.MIN_SAMPLE["messages"]:
            return None
        base: Dict[str, float] = {}
        for window_map in self._reference:
            for edge, v in window_map.items():
                base[edge] = base.get(edge, 0.0) + v
        n = float(len(self._reference))
        base = {e: v / n for e, v in base.items()}
        return max(0.0, min(1.0, 1.0 - weighted_jaccard(shares, base)))

    def assess(self, now: int) -> Assessment:
        events = self._window(now)
        snapshot = snapshot_state(self._eco)
        memory = self._memory(now, snapshot)
        indicators = compute_indicators(events, min(self.window, max(1, now)),
                                        snapshot=snapshot, created=self._created,
                                        memory=memory)
        shares = indicators.detail.get("edge_shares") or {}
        div = self._divergence(shares, indicators.counts.get("attempted", 0))
        indicators.evaluable["graph_divergence"] = div is not None
        indicators.values["graph_divergence"] = float(div or 0.0)
        zone_alarms = self._zone_alarms(now, memory)
        functional = functional_loss(memory)

        ok = {n: bool(indicators.evaluable.get(n, False)) for n in INDICATOR_NAMES}
        values = indicators.values
        scores = {n: (score(n, values.get(n, 0.0), self.thresholds) if ok[n] else 0.0)
                  for n in INDICATOR_NAMES}
        deviation = {n: (deviates(n, values.get(n, 0.0), self.thresholds) if ok[n] else "none")
                     for n in INDICATOR_NAMES}
        ctx = self.context.read(now, values, ok,
                                float((indicators.context or {}).get("demand_per_tick", 0.0) or 0.0))
        feeds = self.context.feeds_verdict
        anomalous = set(ctx.get("anomalous") or []) if feeds else set()
        # 2026-10-29 correction: with no task open for the whole window the
        # message mix is the housekeeping of an idle facility, not a working
        # facility changed in shape. graph_divergence is still computed and
        # reported, but not admitted as evidence (no firing, no score).
        work_active = self._work_active(now)
        gated: Dict[str, str] = {}
        if not work_active and ok.get("graph_divergence"):
            gated["graph_divergence"] = "no task open in the window"
        # 2026-10-30, the two communication regimes (`regimes.py`): a window
        # whose divergence the regime-matched blend of the active and the
        # frozen workless reference explains is reported, not admitted.
        split = self._regime_split(events, now)
        record = self._divergence_record(div if ok.get("graph_divergence") else None,
                                         shares, split, gated.get("graph_divergence"))
        if record["explanation"] == REGIME_EXPLANATION:
            gated["graph_divergence"] = REGIME_EXPLANATION
        anomalous -= set(gated)

        kinds: List[str] = []
        evidence: List[str] = []
        hits: Dict[str, Optional[str]] = {n: None for n in INDICATOR_NAMES}
        not_evaluated: List[str] = []
        kind_score: Dict[str, float] = {}
        for kind in KIND_NAMES:
            members = MEMBERS[kind]
            if not any(ok[n] for n in members):
                not_evaluated.append(kind)
            fired = [n for n in members if deviation[n] == "up" and n not in gated]
            # Every kind alike: its largest member score. (ZONE_SEVERITY, which
            # counted each stopped zone as a whole kind, was withdrawn on
            # 2026-10-29: the loss of function is reported beside the state as
            # `functional_loss`, not added to the severity the DK test reads.)
            kind_score[kind] = max((scores[n] for n in members if n not in gated), default=0.0)
            if fired:
                kinds.append(kind)
                for n in fired:
                    hits[n] = kind
                    th = self.thresholds[n].value
                    evidence.append(f"{n.replace('_', ' ')} {values[n]:.3g} > {th:g} ({kind})")

        # Phase 2 in "verdict" mode, as the specification's section 3 allows:
        # a kind whose only evidence is contextual (anomalous indicators, no
        # operational limit crossed) can raise the state to DEVIATING and no
        # further. It is not confirmed, counts no layer and no persistence,
        # and adds nothing to the severity.
        context_only: List[str] = []
        if feeds:
            for kind in KIND_NAMES:
                if kind in kinds:
                    continue
                extra = [n for n in MEMBERS[kind] if n in anomalous]
                if extra:
                    context_only.append(kind)
                    for n in extra:
                        hits[n] = kind
                        evidence.append(
                            f"{n.replace('_', ' ')} {values[n]:.3g}: z {ctx['z'][n]:.2f} > "
                            f"{ctx['z_star'][n]:.2f} at demand {ctx['demand']:.3f} ({kind}, context)")
        ctx["context_only_kinds"] = list(context_only)

        # Severity: the mean over the eight kinds of each kind's largest
        # exceedance. A fixed divisor, so windows compare.
        severity = sum(kind_score.values()) / float(len(KIND_NAMES))

        for k in KIND_NAMES:
            self._kind_streak[k] = self._kind_streak[k] + 1 if k in kinds else 0
        confirmed = [k for k in kinds if k in self._last_kinds]
        layers = layers_of(kinds)
        breadth = float(indicators.breadth.get("share", 0.0))

        state, why = classify(kinds, confirmed, self._kind_streak)
        evidence.extend(why)
        # UNSTABLE is part of CSD (2026-12-17): the evidence state is passed
        # to the criticality stages as CSD's second trigger.
        dk = self._dk_at(now, snapshot, values, unstable=state is OperationalState.UNSTABLE)
        if dk.get("rct"):
            state = OperationalState.RCT
            evidence.append(
                "RCT: persistent departure from the healthy regime of "
                + ", ".join(NAMES[d] for d in dk["rct_dimensions"])
                + {"warned": " after CSD",
                   "unwarned": " with no warning before it",
                   }.get(dk.get("warning"), " (warning not assessable: CSD not yet computable)")
                + ("; Dragon King on " + ", ".join(NAMES[d] for d in dk["dk_dimensions"])
                   if dk.get("dragon_king") else ""))
        if context_only and state is OperationalState.STABLE:
            state = OperationalState.DEVIATING
            evidence.append("context-only warning: unusual for a healthy post office at this "
                            "demand, no operational limit crossed (DEVIATING at most)")

        previous = self.current.state if self.current else None
        if previous in ESCALATED and state is OperationalState.STABLE:
            state = OperationalState.RECOVERY
            evidence = [f"back to normal from {previous.value}"] + evidence
            if self._last_context_only:
                evidence.append("the end of a context-only warning, not recovery from a "
                                "confirmed disturbance")

        # The one learned shape: the structural reference learns from windows
        # with no evidence at all, or from any window until it is formed.
        # Only windows with work in them (2026-10-29): an idle facility's
        # housekeeping is not the shape of the working facility.
        # And only the messages sent on active ticks (2026-10-30): the
        # housekeeping of workless ticks is not the shape of the working
        # facility either. Where the regime could not be read, the window's
        # messages as before.
        if shares and work_active and (not kinds or len(self._reference) < T.REFERENCE_MIN):
            learned = split["active_shares"] if split is not None else dict(shares)
            if learned:
                self._reference.append(learned)
        self._last_kinds = kinds
        self._last_context_only = bool(context_only) and not kinds
        kinds = kinds + context_only

        assessment = Assessment(
            tick=now, state=state, previous=previous, indicators=indicators,
            scores=scores, evidence=evidence, kinds=kinds, layers=layers,
            confirmed=confirmed, severity=severity, breadth=breadth,
            enough_activity=bool(events),
            evaluable=ok, deviation=deviation, in_evidence=hits,
            thresholds={n: t.value for n, t in self.thresholds.items()},
            not_evaluated=not_evaluated, snapshot=snapshot, context=ctx,
            zone_alarms=zone_alarms, functional_loss=functional, gated=gated,
            divergence=record, dk=dk)
        self.current = assessment
        self.history.append(assessment)
        if len(self.history) > HISTORY:
            del self.history[:len(self.history) - HISTORY]
        return assessment

    # ------------------------------------------------- the human gate
    def validate(self, by: str = "operator", note: str = "") -> Optional[Assessment]:
        return self._decide(DiscoveryStatus.VALIDATED, by, note)

    def activate(self, by: str = "operator", note: str = "") -> Optional[Assessment]:
        if self.current is None or self.current.status is not DiscoveryStatus.VALIDATED:
            return None
        return self._decide(DiscoveryStatus.ACTIVE, by, note)

    def dismiss(self, by: str = "operator", note: str = "") -> Optional[Assessment]:
        return self._decide(DiscoveryStatus.DISMISSED, by, note)

    def _decide(self, status: DiscoveryStatus, by: str, note: str):
        from datetime import datetime, timezone

        if self.current is None:
            return None
        self.current.status = status
        self.current.decided_by = by or "operator"
        self.current.decided_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.current.note = note
        return self.current

    # ---------------------------------------------------------------- state
    def series(self, limit: int = 120) -> Dict[str, Any]:
        rows = self.history[-int(limit):]
        return {
            "ticks": [row.tick for row in rows],
            "states": [row.state.value for row in rows],
            "severity": [round(row.severity, 4) for row in rows],
            "indicators": {name: [round(float(row.indicators.values.get(name, 0.0)), 4)
                                  for row in rows] for name in INDICATOR_NAMES},
        }

    def state(self) -> Dict[str, Any]:
        current = self.current
        return {
            "version": "v2",
            "every": self.every, "window": self.window,
            "baseline": self.baseline,
            "assessments": len(self.history),
            "persistence": max(self._kind_streak.values()) if self._kind_streak else 0,
            "current": current.as_dict() if current else None,
            "counts": {s.value: sum(1 for row in self.history if row.state is s)
                       for s in OperationalState},
            "validated": sum(1 for row in self.history if row.status is DiscoveryStatus.VALIDATED),
            "dismissed": sum(1 for row in self.history if row.status is DiscoveryStatus.DISMISSED),
            "thresholds": {n: {"value": t.value, "basis": t.basis}
                           for n, t in self.thresholds.items()},
            "context": {"mode": self.context.mode, "available": self.context.available,
                        "feeds_verdict": self.context.feeds_verdict,
                        "error": self.context.error},
            "zone_alarms": {"open": [dict(a) for a in self._alarms.values()],
                            "log": [dict(a) for a in self.alarm_log[-50:]]},
            "dk": {"available": self.dk.calibrated, "error": self.dk_error,
                   "csd_raised": sum(1 for e in self.dk_log if e["kind"] == "csd"),
                   "last_csd_at": next((e["tick"] for e in reversed(self.dk_log)
                                        if e["kind"] == "csd"), None),
                   "rcts": sum(1 for e in self.dk_log if e["kind"] == "rct"),
                   "last_rct_at": next((e["tick"] for e in reversed(self.dk_log)
                                        if e["kind"] == "rct"), None),
                   "dragon_king_events": sum(1 for e in self.dk_log if e["kind"] == "dragon_king"),
                   "dragon_kings": [e for e in self.dk_log if e["kind"] == "dragon_king"][-20:],
                   "log": [_plain(e) for e in self.dk_log[-50:]]},
        }
