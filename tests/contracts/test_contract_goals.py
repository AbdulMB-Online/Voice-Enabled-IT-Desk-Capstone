"""What the orchestrator asks Conversation for, and why Conversation comes back."""

from typing import Any

import pytest
from pydantic import ValidationError

from deskagent.contracts import (
    GOAL,
    AgreeToWrite,
    AttemptResult,
    CallFacts,
    Confirmation,
    GetDetail,
    GoalEnd,
    GoalResult,
    NoteAction,
    RedactedText,
    Slot,
    TicketRef,
    TryStep,
    Unresolved,
)

NOTE = NoteAction(ticket_ref=TicketRef("IT-1"))
YES = Confirmation(action_fingerprint=NOTE.fingerprint, facts_revision=1, agreed=True, turn=2)
NO = YES.model_copy(update={"agreed": False})
FACTS = CallFacts.model_validate(
    {"call_id": "CALL-1", "revision": 1, "channel": "app", "started_at": "2026-09-03T13:04:00"}
)


@pytest.mark.parametrize(
    "goal",
    [
        GetDetail(slot=Slot.RESOURCE, need_number=1, tries=3),
        TryStep(need_number=1, article_id="KB-1", step=2),
        AgreeToWrite(need_number=1, action=NOTE),
    ],
    ids=lambda goal: goal.kind,
)
def test_goal_round_trips_as_its_own_type(goal: Any) -> None:
    assert GOAL.validate_json(goal.model_dump_json()) == goal


@pytest.mark.parametrize("slot", [Slot.EMPLOYEE_ID, Slot.LOCATION])
def test_get_detail_of_the_whole_call_takes_no_need(slot: Slot) -> None:
    with pytest.raises(ValidationError):
        GetDetail(slot=slot, need_number=1, tries=3)


def test_get_detail_of_a_need_names_the_need() -> None:
    with pytest.raises(ValidationError):
        GetDetail(slot=Slot.RESOURCE, tries=3)


@pytest.mark.parametrize(
    "extra",
    [
        {"end": GoalEnd.REACHED, "confirmation": YES},
        {"end": GoalEnd.DECLINED, "confirmation": NO},
        {"end": GoalEnd.REACHED, "attempt": AttemptResult.FIXED},
        {"end": GoalEnd.REACHED, "attempt": AttemptResult.COULD_NOT_TRY},
        {"end": GoalEnd.DECLINED, "confirmation": NO, "attempt": AttemptResult.STILL_FAILING},
        {"end": GoalEnd.REACHED},
        {"end": GoalEnd.CHANGED},
        {"end": GoalEnd.SECURITY_CONCERN},
        {"end": GoalEnd.GAVE_UP},
        {"end": GoalEnd.SILENT},
        {"end": GoalEnd.HUNG_UP},
        {
            "end": GoalEnd.UNRESOLVED,
            "unresolved": Unresolved(slot=Slot.DEVICE, said=RedactedText("the old one")),
        },
    ],
    ids=str,
)
def test_goal_result_accepts_what_its_end_allows(extra: dict[str, Any]) -> None:
    assert GoalResult(facts=FACTS, **extra).end is extra["end"]


@pytest.mark.parametrize(
    "extra",
    [
        {"end": GoalEnd.REACHED, "confirmation": NO},
        {"end": GoalEnd.DECLINED, "confirmation": YES},
        {"end": GoalEnd.DECLINED},
        {"end": GoalEnd.SILENT, "confirmation": YES},
        {"end": GoalEnd.CHANGED, "confirmation": YES},
        {"end": GoalEnd.CHANGED, "attempt": AttemptResult.FIXED},
        {"end": GoalEnd.DECLINED, "confirmation": NO, "attempt": AttemptResult.FIXED},
        {"end": GoalEnd.DECLINED, "attempt": AttemptResult.STILL_FAILING},
        {"end": GoalEnd.UNRESOLVED},
        {"end": GoalEnd.REACHED, "unresolved": Unresolved(slot=Slot.DEVICE, said="x")},
    ],
    ids=str,
)
def test_goal_result_refuses_what_its_end_does_not_allow(extra: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        GoalResult(facts=FACTS, **extra)
