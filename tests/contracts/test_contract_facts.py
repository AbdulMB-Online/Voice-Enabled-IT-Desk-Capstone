from datetime import datetime

import pytest
from pydantic import ValidationError

from deskagent.contracts import (
    CallFacts,
    CallId,
    Channel,
    Detail,
    DetailStatus,
    Need,
    RedactedText,
    ResourceId,
)


def need(number: int) -> Need:
    return Need(number=number, statement=RedactedText("needs access"))


def facts(*needs: Need, revision: int = 1) -> CallFacts:
    return CallFacts(
        call_id=CallId("CALL-B011"),
        revision=revision,
        channel=Channel.APP,
        started_at=datetime(2026, 9, 3, 13, 4),
        needs=needs,
    )


def test_call_facts_holds_more_than_one_need() -> None:
    assert [item.number for item in facts(need(1), need(2)).needs] == [1, 2]


def test_call_facts_two_needs_with_one_number_are_refused() -> None:
    with pytest.raises(ValidationError, match="need numbers"):
        facts(need(1), need(1))


def test_call_facts_revision_starts_at_one() -> None:
    with pytest.raises(ValidationError):
        facts(revision=0)


@pytest.mark.parametrize(
    ("status", "usable"),
    [(DetailStatus.HEARD, False), (DetailStatus.KEYED, False), (DetailStatus.CONFIRMED, True)],
)
def test_detail_is_confirmed_only_when_the_caller_agreed(
    status: DetailStatus, usable: bool
) -> None:
    detail = Detail[ResourceId](value=ResourceId("RES-451"), status=status, turn=2)

    assert detail.confirmed is usable


@pytest.mark.parametrize("deadline", ["25:00", "9am", "11:60"])
def test_need_deadline_that_is_not_a_time_is_refused(deadline: str) -> None:
    with pytest.raises(ValidationError):
        Need.model_validate(
            {
                "number": 1,
                "statement": "x",
                "deadline": {"value": deadline, "status": "heard", "turn": 1},
            }
        )


def test_call_facts_start_time_with_a_time_zone_is_refused() -> None:
    with pytest.raises(ValidationError, match="timezone"):
        CallFacts.model_validate(
            {"call_id": "C", "revision": 1, "channel": "app", "started_at": "2026-09-03T13:04:00Z"}
        )
