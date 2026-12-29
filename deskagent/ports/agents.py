"""What the orchestrator needs from each agent. Agents never call each other.

An agent is made for one call and holds only its own guarded ports, so no context is passed.
Any method may raise a PortError, and the call is then handed off.
"""

from typing import Protocol

from deskagent.contracts import (
    CallEnding,
    CallFacts,
    CallOpening,
    CriticCode,
    CriticVerdict,
    Decision,
    Goal,
    GoalResult,
    HandedOff,
    HandOff,
    IdentityResult,
    Proceed,
    RedactedText,
    ResolutionStep,
    ReviewRequest,
    SendResult,
    TriageRequest,
    WriteProposal,
)


class ConversationAgent(Protocol):
    """The only agent that speaks to the caller."""

    async def open(self, opening: CallOpening) -> CallFacts:
        """The first facts, with one need for each thing the caller asked for."""
        ...

    async def pursue(self, goal: Goal, facts: CallFacts) -> GoalResult:
        """Takes as many turns as the goal needs. Does not record the facts or the answer."""
        ...

    async def finish(self, ending: CallEnding, facts: CallFacts) -> None:
        """Tells the caller how it ended, and says goodbye with a close turn."""
        ...


class IdentityAgent(Protocol):
    async def identify(self, facts: CallFacts) -> IdentityResult:
        """Called only with an employee number the caller confirmed or keyed in, and that
        Conversation found in the directory. Called once, or again with a number confirmed again
        after `Blocked(CALLER_SPOKE)`, which means the caller spoke before a push could leave."""
        ...


class TriageAgent(Protocol):
    async def urgent(self, facts: CallFacts) -> HandOff | None:
        """A suspected compromise in any need. Asked for every new set of facts, before
        anything else, so it must not read private records or wait for verification."""
        ...

    async def decide(self, request: TriageRequest) -> Decision:
        """Asks for the employee number when the need cannot be decided without identity."""
        ...


class TicketAgent(Protocol):
    def propose(
        self,
        decision: Proceed,
        facts: CallFacts,
        refused_for: tuple[CriticCode, ...] = (),
        steps: tuple[ResolutionStep, ...] = (),
    ) -> WriteProposal | None:
        """None when the decision writes nothing. A refused proposal is never sent again, so
        after a refusal the same action needs different words."""
        ...

    async def send(self, facts: CallFacts, proposal: WriteProposal) -> SendResult: ...

    async def hand_off(
        self, decision: HandOff, summary: RedactedText | None = None
    ) -> HandedOff: ...


class CriticAgent(Protocol):
    async def review(self, request: ReviewRequest) -> CriticVerdict:
        """Records its own verdict with the gateway, which takes one from nobody else. The steps
        given hold only the instructions tried for the need under review."""
        ...
