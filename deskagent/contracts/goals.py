"""What the orchestrator asks Conversation for, and why Conversation comes back.

One goal can take several turns: ask, silence, repeat, read back, correct. How to get there is
Conversation's job. It comes back early when carrying on would be wrong.
"""

from typing import Annotated, Literal, Self

from pydantic import ConfigDict, Tag, TypeAdapter, model_validator

from deskagent.contracts.base import Contract, Count, RedactedText, discriminate
from deskagent.contracts.enums import AttemptResult, GoalEnd, Outcome, Slot
from deskagent.contracts.facts import CallFacts
from deskagent.contracts.ids import ArticleId, GroupId, IncidentRef, QueueId, TicketRef
from deskagent.contracts.review import Confirmation
from deskagent.contracts.writes import ConfirmableWrite

SLOTS_OF_THE_CALL = frozenset({Slot.EMPLOYEE_ID, Slot.LOCATION})


class GetDetail(Contract):
    """Ask for one detail, read it back, and return it confirmed or keyed in."""

    kind: Literal["get_detail"] = "get_detail"
    slot: Slot
    need_number: Count | None = None
    tries: Count

    @model_validator(mode="after")
    def _a_detail_of_the_call_has_no_need(self) -> Self:
        if (self.slot in SLOTS_OF_THE_CALL) != (self.need_number is None):
            raise ValueError("name the need, unless the detail is about the whole call")
        return self


class TryStep(Contract):
    """Give the caller one article step, and ask whether the original task works now."""

    kind: Literal["try_step"] = "try_step"
    need_number: Count
    article_id: ArticleId
    step: Count


class AgreeToWrite(Contract):
    """Read the action and its target back, and get an explicit yes or no."""

    kind: Literal["agree_to_write"] = "agree_to_write"
    need_number: Count
    action: ConfirmableWrite


Goal = Annotated[
    Annotated[GetDetail, Tag("get_detail")]
    | Annotated[TryStep, Tag("try_step")]
    | Annotated[AgreeToWrite, Tag("agree_to_write")],
    discriminate("kind"),
]
GOAL: TypeAdapter[Goal] = TypeAdapter(Goal, config=ConfigDict(hide_input_in_errors=True))


class Unresolved(Contract):
    """The caller's own words for a detail, for an agent that may look it up."""

    slot: Slot
    said: RedactedText


class GoalResult(Contract):
    """The facts are always the latest, with a higher revision if anything changed."""

    end: GoalEnd
    facts: CallFacts
    confirmation: Confirmation | None = None  # the answer to AgreeToWrite
    attempt: AttemptResult | None = None  # the answer to TryStep
    unresolved: Unresolved | None = None

    @model_validator(mode="after")
    def _holds_what_its_end_allows(self) -> Self:
        said_no = self.confirmation is not None and not self.confirmation.agreed
        if said_no != (self.end is GoalEnd.DECLINED):
            raise ValueError("a declined write carries the caller's no, and nothing else does")
        if self.end is not GoalEnd.REACHED and (
            self.attempt is not None or (self.confirmation is not None and not said_no)
        ):
            raise ValueError("only a goal that was reached has an answer")
        if (self.unresolved is not None) != (self.end is GoalEnd.UNRESOLVED):
            raise ValueError("the caller's words are given exactly when unresolved")
        return self


class CallEnding(Contract):
    """What to tell the caller before the goodbye. Every write and handoff is already done."""

    outcome: Outcome
    reference: TicketRef | IncidentRef | None = None
    next_owner: GroupId | QueueId | None = None
    handed_off: bool = False  # a queue has confirmed it. Never promise a follow-up without this
