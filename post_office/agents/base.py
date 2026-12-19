"""
What every agent in the ecosystem has in common.

An agent here is a small, self-contained thing: it has an identity, a place in
the hierarchy, an inbox, a brain for its judgement calls, and one method that
runs once per tick. It reaches the outside world through exactly two handles --
`send`, which the bus gives it, and `world`, which holds the facility, the
tasks and the fleet.

What an agent may not do, anywhere in this package:

  * call another agent's methods, or touch another agent's attributes;
  * send a message as somebody else (the bus closes over the sender's id);
  * take a judgement call without asking its brain (its rules), so every
    judgement is recorded and validated in one place.

`step()` is deliberately shaped as "read the inbox, then do your own work".
Agents that only react implement `handle`; agents that also have standing
duties -- the resource agent watching batteries, the planner watching the
intake dock -- implement `tick_work` as well.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence

from ..communication.bus import MessageBus
from ..communication.directory import AgentKind
from ..communication.events import EventCategory
from ..communication.message import Message, MessageType
from ..core.world import World
from ..policy import PolicyGate, Proposal
from .brain import Answer, Brain, DeterministicBrain, Question
#: The telemetry word every decision ends with (`status`).
DETERMINISTIC = "deterministic"
from .reasoning import (DEFAULT_POLICY, POLICIES, REASONS, Trigger, TriggerSet,
                        rule_insufficient)



class BaseAgent:
    """An addressable participant with a brain and one tick of work to do."""

    kind: AgentKind = AgentKind.EXPERT

    def __init__(self, agent_id: str, role: str,
                 parent_id: Optional[str] = None,
                 brain: Optional[Brain] = None) -> None:
        self.agent_id = agent_id
        self.role = role
        self.parent_id = parent_id
        self.brain: Brain = brain or DeterministicBrain()
        self.world: Optional[World] = None
        self.bus: Optional[MessageBus] = None
        self._send: Optional[Callable[..., Optional[Message]]] = None
        self.received = 0
        self.sent = 0
        #: A perturbation's hand on what this agent is told, or None -- which
        #: is what it is for every agent in every ordinary run. Installed by
        #: an injector for the length of a window and removed afterwards, so
        #: that "no perturbation" is the absence of a filter rather than a
        #: filter that does nothing.
        self.facts_filter = None
        self.decisions: List[Dict[str, Any]] = []
        #: Serial for this agent's decisions, so each one has an id the
        #: requests made inside it can be joined to.
        self._decisions_made = 0
        #: When this agent's decisions stop being routine. Empty means every
        #: decision is routine, which is the right default for an agent that
        #: has not thought about the question.
        self.triggers = TriggerSet()
        #: How far a rule's answer has to fall short before the decision is
        #: flagged: `insufficient` (no rule, no admissible answer, or a
        #: condition the agent declared that means its rule cannot be trusted
        #: here) or `any_trigger` (every fired condition is flagged). Set from
        #: the configuration by the ecosystem; see `reasoning.rule_insufficient`.
        self.trigger_policy = DEFAULT_POLICY
        #: Running tally, so a stressed run can be read without the trace.
        #: `gate_refusals` is spelled out rather than called `refused`,
        #: because more than one agent already counts something it turned
        #: away under that name and a silent collision here would report
        #: refused parcels as refused decisions.
        self.reasoned = 0
        self.gate_refusals = 0
        self.trigger_counts: Dict[str, int] = {}
        #: Conditions that fired while the rule's answer stood, by reason.
        self.noted_counts: Dict[str, int] = {}
        #: Where each decision's answer came from, counted (`deterministic`).
        self.path_counts: Dict[str, int] = {}
        #: Decisions by how they were handled (`rule_sufficient`,
        #: `rule_flagged`).
        self.handling_counts: Dict[str, int] = {}
        #: Whether a condition that says the rule covers its case is believed:
        #: `authoritative` (it is -- the condition is noted and the rule
        #: answers) or `legacy` (conditions are read as they always were).
        #: Only the app's Normal-scenario runs are authoritative. Set by the
        #: ecosystem.
        self.rule_coverage = "legacy"
        self.install_rules()
        self.install_triggers()

    # ----------------------------------------------------------------- setup
    def install_rules(self) -> None:
        """
        Register this agent's deterministic rules on its brain.

        Subclasses override this rather than the constructor.
        """

    def install_triggers(self) -> None:
        """
        Declare when this agent's decisions stop being routine.

        Overridden beside `install_rules`, because the two are halves of the
        same statement: the rule says what the ordinary answer is, and the
        trigger says when the ordinary answer is a hard case worth flagging.
        An agent that declares nothing here flags nothing.
        """

    def rules(self) -> Optional[DeterministicBrain]:
        """The deterministic brain to register rules on."""
        if isinstance(self.brain, DeterministicBrain):
            return self.brain
        fallback = getattr(self.brain, "fallback", None)
        return fallback if isinstance(fallback, DeterministicBrain) else None

    def attach(self, bus: MessageBus, world: World) -> None:
        """Join the ecosystem. Registration is what makes the agent addressable."""
        self.bus = bus
        self.world = world
        bus.register(self.agent_id, self.kind, role=self.role,
                     parent_id=self.parent_id)
        self._send = bus.sender_for(self.agent_id)
        self.on_attach()

    def on_attach(self) -> None:
        """Anything an agent wants to do once it knows who it is."""

    def _rule_covered(self) -> Optional[bool]:
        """
        What a condition says when its rule has an explicit branch for the case.

        For a condition to return as `Trigger(..., rule_sufficient=...)`: True
        when rule coverage is authoritative -- the condition is noted and the
        rule answers -- and None otherwise, which leaves the reason to decide
        exactly as it did before rule coverage was a setting.
        """
        return True if self.rule_coverage == "authoritative" else None

    def rule_covers(self, kind: str, answer: Answer, question: Question) -> bool:
        """
        Whether the rule's `answer` settles the case a fired condition describes.

        A condition reads the facts and says "this is a hard case"; it cannot
        see the rule's answer. An agent that knows its rule has a branch for
        exactly that case, and can tell from the answer that the branch was
        taken, says so here, and the decision is recorded as `rule_sufficient`.
        False (the default) leaves the decision to the condition, as before.
        """
        return False

    # -------------------------------------------------------------- speaking
    def send(self, receiver: str, message_type: MessageType,
             content: Optional[Dict[str, Any]] = None,
             correlation_id: str = "", text: str = "",
             in_reply_to: Optional[str] = None) -> Optional[Message]:
        if self._send is None:
            raise RuntimeError(f"{self.agent_id} is not attached to a bus")
        message = self._send(receiver, message_type, content or {},
                             correlation_id, text, in_reply_to)
        if message is not None:
            self.sent += 1
        return message

    def reply(self, to: Message, message_type: MessageType,
              content: Optional[Dict[str, Any]] = None,
              text: str = "") -> Optional[Message]:
        return self.send(to.sender, message_type, content or {},
                         correlation_id=to.correlation_id, text=text,
                         in_reply_to=to.message_id)

    # -------------------------------------------------------------- thinking
    def decide(self, kind: str, prompt: str, options: Sequence[Any] = (),
               correlation_id: str = "", **facts) -> Answer:
        """
        Take one decision, the whole way through, and write down what happened.

            perceive  the facts this decision was given
            triage    routine, or a hard case the agent has declared?
            answer    the agent's rule
            validate  schema, then policy, then the state of the floor
            record    mode, trigger, verdict, rationale

        Every agent is rule-based. The triage step names the hard cases the
        agent declared (`install_triggers`), so a run can count them; a
        flagged decision is answered by asking the rule again, and the record
        says why it was flagged. The validation step means that nothing an
        agent proposes reaches the floor unchecked.

        A refusal is not an error and does not stop the decision. The agent's
        own rule answers instead, the refusal is counted by stage, and the run
        carries on; under stress those counts are a measurement rather than a
        fault report.
        """
        # The facts this decision is taken from, as they reach the agent. A
        # perturbation may sit here and hand it a picture of the facility that
        # is wrong but well-formed; outside one this is a None check. What the
        # agent then does with that picture is its own, and whatever it
        # proposes still goes through the gate below.
        given = dict(facts)
        if self.facts_filter is not None:
            try:
                given = dict(self.facts_filter(kind, given))
            except Exception:
                given = dict(facts)      # a broken filter must not stop a run
        self._decisions_made += 1
        decision_id = f"{self.agent_id}:{kind}:{self.tick}:{self._decisions_made}"
        # Minted before the question rather than after, so the question can
        # carry it: `(tick, kind)` is not a key -- two robots blocked in one
        # tick give this agent two `resolve_block` decisions with identical
        # coordinates.
        question = Question(kind=kind, asked_by=self.agent_id, prompt=prompt,
                            options=tuple(options), facts=given,
                            correlation_id=correlation_id,
                            decision_id=decision_id)

        # ---- triage ----------------------------------------------------
        # The rule answers first, whenever there is one. A decision is
        # flagged when that answer is insufficient: no rule, no admissible
        # answer, a rule that says it is unsure, or a condition the agent
        # declared that means its rule cannot be trusted here (ambiguity,
        # conflict, a previous attempt that failed, a condition that could
        # not be judged). A condition that merely describes pressure --
        # contention, a deadline near -- is noted on the decision.

        if self.rule_coverage == "authoritative":
            # A condition the rule covers is noted, not acted on -- and must
            # not hide one after it that the rule does not cover.
            fired = self.triggers.fired(kind, question.facts)
            noticed = next((t for t in fired if t.rule_sufficient is not True),
                           fired[0] if fired else None)
        else:
            noticed = self.triggers.check(kind, question.facts)
        rules = self.rules()
        rule_answer: Optional[Answer] = None
        rule_error = ""                  # why the rule could not answer, if it raised
        if rules is not None and rules.knows(kind):
            try:
                rule_answer = rules.answer(question)
            except Exception as error:
                # A rule that cannot run is a rule that is insufficient; the
                # decision still has to be taken.
                rule_error = f"rule failed: {type(error).__name__}: {error}"
                noticed = noticed or Trigger(REASONS.UNKNOWN,
                                             f"rule failed: {type(error).__name__}")
        # Whether the rule's own answer settles the case the condition
        # describes (`rule_covers`): judged on the answer, which a condition,
        # reading only the facts, cannot see. Recorded in `handling`.
        covered = False
        if noticed is not None and rule_answer is not None and not rule_error:
            try:
                covered = bool(self.rule_covers(kind, rule_answer, question))
            except Exception:
                covered = False
        trigger = rule_insufficient(rule_answer, question.options, noticed,
                                    policy=self.trigger_policy)
        noted = noticed.reason if (noticed is not None and trigger is None) else ""

        # ---- answer ----------------------------------------------------
        if trigger is None:
            answer = rule_answer
            handling = "rule_sufficient"
        else:
            handling = "rule_sufficient" if covered else "rule_flagged"
            self.reasoned += 1
            self.trigger_counts[trigger.reason] = \
                self.trigger_counts.get(trigger.reason, 0) + 1
            if rule_error:
                # The rule raised: asking it again would raise again and stop
                # the tick.
                answer = self._default_answer(question, rule_answer, rule_error,
                                              "the rule could not answer")
            else:
                answer = self.brain.answer(question)
        return self._conclude(kind, question, rules, rule_error, trigger, noted,
                              handling, correlation_id, decision_id, facts, answer)

    def _conclude(self, kind: str, question: Question, rules: Optional[DeterministicBrain],
                  rule_error: str, trigger: Optional[Trigger], noted: str,
                  handling: str, correlation_id: str, decision_id: str,
                  facts: Dict[str, Any], answer: Answer) -> Answer:
        """Validate an answer at the gate and record the decision."""
        # ---- validate --------------------------------------------------
        verdict = self._validate(kind, answer, question)
        if not verdict.ok:
            self.gate_refusals += 1
            # The decision still has to be taken. The rule takes it, and the
            # answer says plainly that it is a second attempt -- a refused
            # proposal silently replaced by a lawful one is how a run comes to
            # look healthier than it was.
            replacement = None
            if rules is not None and rules.knows(kind) and not rule_error:
                try:
                    replacement = rules.answer(question)
                except Exception as error:      # a refusal must not become a crash
                    rule_error = f"rule failed: {type(error).__name__}: {error}"
            if replacement is not None:
                answer = Answer(replacement.choice,
                                f"{verdict.violation}; {replacement.reason}",
                                source=f"{answer.source}:rule-after-refusal",
                                confidence=replacement.confidence)
            else:
                answer = Answer(None, verdict.violation,
                                source=f"{answer.source}:refused", confidence=0.0)

        # ---- record ----------------------------------------------------
        mode = path = "deterministic"
        status = DETERMINISTIC
        self.path_counts[path] = self.path_counts.get(path, 0) + 1
        record = {"tick": self.tick, "kind": kind, "decision_id": decision_id,
                  "choice": answer.choice, "source": answer.source, "path": path,
                  "mode": mode, "reason": answer.reason,
                  "trigger": trigger.reason if trigger else "",
                  "trigger_detail": trigger.detail if trigger else "",
                  # Pressure the agent noticed while its rule still answered.
                  "noted": noted,
                  "validation": "ok" if verdict.ok else verdict.stage,
                  "status": status,
                  # How the decision was handled: `rule_sufficient` (the rule's
                  # answer stood) or `rule_flagged` (a declared hard case: the
                  # rule was asked again and its answer recorded with the
                  # reason the case was flagged).
                  "handling": handling}
        if rule_error:
            record["rule_error"] = rule_error
        self.handling_counts[handling] = self.handling_counts.get(handling, 0) + 1
        if noted:
            self.noted_counts[noted] = self.noted_counts.get(noted, 0) + 1
        self.decisions.append(record)
        if len(self.decisions) > 200:
            del self.decisions[:100]
        if self.world is not None:
            self.world.logger.emit(
                EventCategory.AGENT, "decision", tick=self.tick,
                actor=self.agent_id, correlation_id=correlation_id,
                decision=kind, choice=str(answer.choice),
                source=answer.source, reason=answer.reason, facts=dict(facts),
                call_id=decision_id, mode=mode, path=path,
                trigger=record["trigger"], trigger_detail=record["trigger_detail"],
                noted=record["noted"],
                validation=record["validation"], violation=verdict.violation,
                status=status, handling=handling,
                **({"rule_error": rule_error} if rule_error else {}),
            )
        return answer

    # ------------------------------------------------ how a decision ended
    @staticmethod
    def _default_answer(question: Question, rule_answer: Optional[Answer],
                        rule_error: str, why: str) -> Answer:
        """
        The answer when the rule gave nothing usable.

        The first admissible option, as `DeterministicBrain` answers a question
        it has no rule for, with confidence 0 and the reason spelled out. A
        free-form question (no options) has no default and gets no answer.
        """
        cause = rule_error or ("no rule answer" if rule_answer is None
                               else f"rule answer {rule_answer.choice!r} is not admissible")
        first = question.options[0] if question.options else None
        return Answer(first, f"{cause}; {why}; first admissible option",
                      source="default", confidence=0.0)

    def _validate(self, kind: str, answer: Answer, question: Question):
        """
        Put the proposed action through the gate, whoever proposed it.

        The gate belongs to the world rather than to the agent: an agent that
        owned the thing permitting its own actions would be permitting them.
        A run assembled without one is still valid -- a bare agent in a unit
        test, for instance -- and then nothing is refused.
        """
        gate = getattr(self.world, "gate", None) if self.world is not None else None
        if gate is None:
            from ..policy.gate import PERMITTED
            return PERMITTED
        return gate.check(Proposal(
            kind=kind, agent_id=self.agent_id, choice=answer.choice,
            options=question.options, facts=question.facts,
            reason=answer.reason, source=answer.source))

    # ------------------------------------------------------------------ tick
    @property
    def tick(self) -> int:
        return self.world.tick if self.world is not None else 0

    def step(self) -> None:
        """Read the inbox, then do whatever this agent does unprompted."""
        if self.bus is None:
            return
        for message in self.bus.inbox(self.agent_id):
            self.received += 1
            self.handle(message)
        self.tick_work()

    def handle(self, message: Message) -> None:
        """React to one message. Most agents spend most of their life here."""

    def tick_work(self) -> None:
        """Standing duties that nobody has to ask for."""

    # ----------------------------------------------------------------- state
    def state(self) -> Dict[str, Any]:
        """Agent-specific state, for the API. Subclasses extend this."""
        return {}

    def as_dict(self) -> dict:
        return {
            "agent_id": self.agent_id,
            "role": self.role,
            "kind": self.kind.value,
            "parent_id": self.parent_id,
            "brain": getattr(self.brain, "name", "brain"),
            "messages_received": self.received,
            "messages_sent": self.sent,
            "recent_decisions": [dict(d) for d in self.decisions[-10:]],
            "state": self.state(),
        }


class SubAgent(BaseAgent):
    """
    A specialist owned by exactly one expert.

    The only structural difference from an expert is the one the spec insists
    on: a sub-agent answers to its parent and to nobody else. It is enforced by
    the bus rather than by this class, but `to_parent` exists so that the
    ordinary case reads as what it is.
    """

    kind = AgentKind.SUBAGENT

    def __init__(self, agent_id: str, role: str, parent_id: str,
                 brain: Optional[Brain] = None) -> None:
        if not parent_id:
            raise ValueError(f"{agent_id}: a sub-agent must have a parent")
        super().__init__(agent_id, role, parent_id=parent_id, brain=brain)

    def to_parent(self, message_type: MessageType,
                  content: Optional[Dict[str, Any]] = None,
                  correlation_id: str = "", text: str = "",
                  in_reply_to: Optional[str] = None) -> Optional[Message]:
        return self.send(self.parent_id, message_type, content or {},
                         correlation_id, text, in_reply_to)

    def handle(self, message: Message) -> None:
        """
        Do the work and answer the parent.

        Sub-agents in this system are request/response by design: they hold no
        long-lived state, which makes them the easiest components in the
        ecosystem to test.
        """
        if message.message_type is not MessageType.SUBTASK_REQUEST:
            return
        result = self.perform(message)
        if result is None:
            return
        self.to_parent(MessageType.SUBTASK_RESULT, result,
                       correlation_id=message.correlation_id,
                       in_reply_to=message.message_id,
                       text=result.pop("_text", ""))

    def perform(self, message: Message) -> Optional[Dict[str, Any]]:
        """The one thing this sub-agent knows how to do."""
        raise NotImplementedError
