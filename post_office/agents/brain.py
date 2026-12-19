"""
Where an agent's judgement lives.

Every agent in this system takes decisions of two very different kinds.
Bookkeeping -- "which of my sub-agents handles a barcode", "mark this task
IN_PROGRESS" -- is mechanical. Judgement -- "is this parcel urgent", "which of
these three robots should take the job", "should the plan be reordered" -- is
a decision with options.

So judgement is asked as a `Question` and answered by a `Brain`: the agent
asks, and gets an `Answer` whose `choice` is one of the options it offered.

    DeterministicBrain   the agent's rules, written in Python: no network,
                         bit-identical between runs with the same seed.
    ConstantBrain        always the same answer; for tests.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence


@dataclass(frozen=True)
class Question:
    """
    One judgement call.

    `options` is the closed list of admissible answers: the rule picks from
    it, and the policy gate checks the answer against it.
    """

    kind: str                       # "classify_priority", "choose_robot", ...
    asked_by: str                   # agent id, so the log says who wondered
    prompt: str                     # the question in words, for the log
    options: Sequence[Any] = ()     # admissible answers; empty means free-form
    facts: Dict[str, Any] = field(default_factory=dict)
    correlation_id: str = ""
    #: The identity of the decision this question belongs to, as the agent
    #: minted it. Carried here so that anything observing the answer can name
    #: the decision record it will become -- which `(tick, kind)` cannot do,
    #: because one agent can take two decisions of one kind in one tick. It is
    #: empty for a question asked outside `BaseAgent.decide`, and a reader that
    #: needs it must treat empty as "unknown" rather than as a key.
    decision_id: str = ""

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "asked_by": self.asked_by,
            "prompt": self.prompt,
            "options": [str(o) for o in self.options],
            "facts": dict(self.facts),
            "correlation_id": self.correlation_id,
            "decision_id": self.decision_id,
        }


@dataclass(frozen=True)
class Answer:
    """What came back, and where it came from."""

    choice: Any
    reason: str = ""
    source: str = "deterministic"    # "deterministic" | "default" | "constant"
    confidence: float = 1.0

    def as_dict(self) -> dict:
        return {
            "choice": self.choice if isinstance(self.choice, (str, int, float, bool,
                                                              type(None)))
            else str(self.choice),
            "reason": self.reason,
            "source": self.source,
            "confidence": self.confidence,
        }


class Brain:
    """The interface."""

    name = "brain"

    def answer(self, question: Question) -> Answer:
        raise NotImplementedError

    def close(self) -> None:
        """Release anything held open. A no-op for the deterministic brain."""


Rule = Callable[[Question], Answer]


class DeterministicBrain(Brain):
    """
    Rules written in Python, one per question kind.

    Each agent registers its own rules at construction, so the logic for "how do
    I decide a priority" sits next to the agent that decides it rather than in a
    central rulebook nobody wants to own.
    """

    name = "deterministic"

    def __init__(self, rules: Optional[Dict[str, Rule]] = None) -> None:
        self._rules: Dict[str, Rule] = dict(rules or {})

    def register(self, kind: str, rule: Rule) -> None:
        self._rules[kind] = rule

    def knows(self, kind: str) -> bool:
        return kind in self._rules

    def answer(self, question: Question) -> Answer:
        rule = self._rules.get(question.kind)
        if rule is None:
            # An unanswerable question should be visible, not silently wrong.
            first = question.options[0] if question.options else None
            return Answer(choice=first, reason=f"no rule for {question.kind!r}",
                          source="deterministic", confidence=0.0)
        return rule(question)


class ConstantBrain(Brain):
    """Always answers the same way. Useful in tests, useless in a run."""

    name = "constant"

    def __init__(self, choice: Any = None, reason: str = "constant") -> None:
        self._choice = choice
        self._reason = reason

    def answer(self, question: Question) -> Answer:
        choice = self._choice
        if question.options and choice not in question.options:
            choice = question.options[0]
        return Answer(choice=choice, reason=self._reason, source="constant")
