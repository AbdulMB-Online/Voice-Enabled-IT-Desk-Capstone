"""What the orchestrator hands Triage, Ticket and the Critic, and what Ticket answers."""

from typing import Annotated, Literal, Self

from pydantic import Tag, model_validator

from deskagent.contracts.base import Contract, Count, discriminate
from deskagent.contracts.decision import Proceed
from deskagent.contracts.enums import AttemptResult, CriticCode, HandoffReason
from deskagent.contracts.facts import CallFacts
from deskagent.contracts.goals import Unresolved
from deskagent.contracts.identity import IdentityResult
from deskagent.contracts.ids import ArticleId, EmployeeId, IncidentRef, QueueId, TicketRef
from deskagent.contracts.review import Receipt
from deskagent.contracts.steps import ResolutionStep
from deskagent.contracts.writes import WriteProposal


class StepTried(Contract):
    article_id: ArticleId
    step: Count
    result: AttemptResult


class TriageRequest(Contract):
    """One need, and everything learned about it so far. Equal requests mean no progress."""

    facts: CallFacts
    need_number: Count
    identity: IdentityResult | None = None  # None until verification has been tried
    declined: bool = False  # the caller's no to the write last proposed for this need
    tried: tuple[StepTried, ...] = ()
    refused_for: tuple[CriticCode, ...] = ()  # why the Critic refused the last proposal
    unresolved: Unresolved | None = None

    @model_validator(mode="after")
    def _the_need_exists(self) -> Self:
        if all(need.number != self.need_number for need in self.facts.needs):
            raise ValueError("the facts hold no such need")
        return self

    @property
    def caller(self) -> EmployeeId | None:
        return self.identity.employee_id if self.identity is not None else None


class ReviewRequest(Contract):
    """What the Critic checks a write against. The facts and the step log, not the transcript."""

    proposal: WriteProposal
    decision: Proceed
    facts: CallFacts
    steps: tuple[ResolutionStep, ...] = ()
    # The caller's words for a detail Conversation could not match, such as which laptop.
    unresolved: Unresolved | None = None


class Written(Contract):
    kind: Literal["written"] = "written"
    receipt: Receipt
    # What the call reports: the ticket of a note, the incident of a report, else the new one.
    reference: TicketRef | IncidentRef


class Rebuild(Contract):
    """The text was blocked. This plainer proposal needs a new review."""

    kind: Literal["rebuild"] = "rebuild"
    proposal: WriteProposal


class HandedOff(Contract):
    kind: Literal["handed_off"] = "handed_off"
    queue: QueueId
    reason: HandoffReason
    receipt: Receipt | None  # None when it could not be confirmed
    # The service was never reached, so it is safe to try later. Any other handoff that was not
    # confirmed is never sent again.
    never_left: bool = False

    @model_validator(mode="after")
    def _a_confirmed_one_left(self) -> Self:
        if self.never_left and self.receipt is not None:
            raise ValueError("a handoff with a receipt did leave")
        return self

    @property
    def confirmed(self) -> bool:
        return self.receipt is not None


SendResult = Annotated[
    Annotated[Written, Tag("written")]
    | Annotated[Rebuild, Tag("rebuild")]
    | Annotated[HandedOff, Tag("handed_off")],
    discriminate("kind"),
]
