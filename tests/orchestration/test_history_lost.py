"""A call goes to a person when the desk cannot keep a history of what it would do."""

from support.calls import CallTest

from deskagent.contracts import HandoffReason, Outcome
from deskagent.contracts.enums import BlockReason
from deskagent.orchestration.call_work import reason_for
from deskagent.ports import Blocked


async def test_call_is_handed_off_while_no_history_can_be_kept() -> None:
    call = CallTest()
    call.world.persistence.failed("step")

    entry = await call.work()

    assert (entry.outcome, call.writes) == (
        Outcome.SECURE_HANDOFF,
        [("handoff", "Q-APP-FOLLOWUP")],
    )


async def test_call_writes_as_usual_once_a_history_is_kept_again() -> None:
    call = CallTest()
    call.world.persistence.failed("step")
    call.world.persistence.answered()

    await call.work()

    assert [kind for kind, _ in call.writes] == ["note"]


def test_reason_for_a_history_that_cannot_be_kept_is_a_dependency() -> None:
    assert reason_for(Blocked(BlockReason.CANNOT_KEEP_RECORDS)) is HandoffReason.DEPENDENCY_DOWN
