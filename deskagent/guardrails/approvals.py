"""The caller's yes and the Critic's approval, for one call.

Nothing here waits, so reserving a write takes both approvals in one step.
"""

from dataclasses import dataclass

from deskagent.contracts import (
    BlockReason,
    CallerEvent,
    CallId,
    ConfirmableWrite,
    ConfirmActionTurn,
    Confirmation,
    CriticVerdict,
    HandoffAction,
    SpeechEvent,
    WriteProposal,
)
from deskagent.ports import Blocked


@dataclass
class _Question:
    """The last time the caller was asked to agree to a write."""

    turn: int
    action_fingerprint: str
    may_be_agreed: bool = False


class ApprovalLedger:
    def __init__(self, call_id: CallId) -> None:
        self._call_id = call_id
        self._revision: int | None = None
        self._question: _Question | None = None
        self._agreed: set[str] = set()  # action fingerprints
        self._approved: set[str] = set()  # proposal fingerprints
        self._refused: set[str] = set()
        self._reserved: dict[str, str] = {}  # proposal fingerprint to action fingerprint
        self._withdrawn: dict[str, BlockReason] = {}  # reservations a no has cancelled

    def facts_are_at(self, revision: int) -> None:
        """Any change cancels every approval. A refusal stands."""
        if revision == self._revision:
            return
        self._revision = revision
        self._question = None
        self._agreed.clear()
        self._approved.clear()
        self._reserved.clear()
        self._withdrawn.clear()

    def question_asked(
        self, turn: int, action: ConfirmableWrite, question: ConfirmActionTurn
    ) -> None:
        """Call before the question is spoken, so it cannot be about a different write."""
        asked = (question.value.action, question.value.target)
        if asked != (action.confirm_action, action.target):
            raise Blocked(BlockReason.WRONG_QUESTION)
        self._question = _Question(turn, action.fingerprint)

    def question_answered(self, turn: int, reply: tuple[CallerEvent, ...]) -> None:
        """Only uninterrupted speech can be a yes. Whether it is one is for Conversation."""
        if self._question is not None and self._question.turn == turn:
            self._question.may_be_agreed = bool(reply) and all(
                isinstance(event, SpeechEvent) and not event.barge_in for event in reply
            )

    def record_confirmation(self, confirmation: Confirmation) -> None:
        action = confirmation.action_fingerprint
        if not confirmation.agreed:
            self._agreed.discard(action)
            self._question = None
            for whole in [w for w, a in self._reserved.items() if a == action]:
                self._withdraw(whole, BlockReason.NOT_CONFIRMED)
            return
        question = self._question
        if (
            question is None
            or not question.may_be_agreed
            or question.turn != confirmation.turn
            or question.action_fingerprint != action
            or confirmation.facts_revision != self._revision
        ):
            raise Blocked(BlockReason.NOT_CONFIRMED)
        self._question = None  # one question gives one yes
        self._agreed.add(action)

    def caller_spoke(self) -> None:
        """They may be taking their yes back, so every yes not yet used has to be given again."""
        self._question = None
        self._agreed.clear()
        for whole in tuple(self._reserved):
            self._withdraw(whole, BlockReason.CALLER_SPOKE)

    def record_verdict(self, proposal: WriteProposal, verdict: CriticVerdict) -> None:
        self._check_current(proposal)
        if verdict.proposal_fingerprint != proposal.fingerprint:
            raise Blocked(BlockReason.NOT_REVIEWED)
        if verdict.approved:
            self._approved.add(proposal.fingerprint)
        else:
            self._refused.add(proposal.fingerprint)
            if proposal.fingerprint in self._reserved:
                self._withdraw(proposal.fingerprint, BlockReason.CRITIC_REFUSED)

    def reserve(self, proposal: WriteProposal) -> None:
        """Takes both approvals, so they allow one write. A handoff needs neither."""
        if isinstance(proposal.action, HandoffAction):
            self._check_call(proposal)
            return
        self._check_current(proposal)
        action, whole = proposal.action.fingerprint, proposal.fingerprint
        if whole in self._refused:
            raise Blocked(BlockReason.CRITIC_REFUSED)
        if action not in self._agreed:
            raise Blocked(BlockReason.NOT_CONFIRMED)
        if whole not in self._approved:
            raise Blocked(BlockReason.NOT_REVIEWED)
        self._agreed.remove(action)
        self._approved.remove(whole)
        self._reserved[whole] = action
        self._withdrawn.pop(whole, None)

    def still_reserved(self, proposal: WriteProposal) -> None:
        """Call again just before sending, in case the facts or an answer changed since."""
        whole = proposal.fingerprint
        if whole not in self._reserved:
            raise Blocked(self._withdrawn.get(whole, BlockReason.STALE_FACTS))

    def release(self, proposal: WriteProposal) -> None:
        """Gives both approvals back. Only for a write proved not recorded."""
        if proposal.fingerprint in self._reserved:
            del self._reserved[proposal.fingerprint]
            self._agreed.add(proposal.action.fingerprint)
            self._approved.add(proposal.fingerprint)

    def _withdraw(self, whole: str, reason: BlockReason) -> None:
        """So that release cannot give back what was since refused."""
        del self._reserved[whole]
        self._withdrawn[whole] = reason

    def _check_call(self, proposal: WriteProposal) -> None:
        if proposal.call_id != self._call_id:
            raise Blocked(BlockReason.WRONG_CALL)

    def _check_current(self, proposal: WriteProposal) -> None:
        self._check_call(proposal)
        if proposal.facts_revision != self._revision:
            raise Blocked(BlockReason.STALE_FACTS)
