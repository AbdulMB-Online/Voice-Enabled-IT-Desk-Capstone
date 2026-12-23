"""The fake can lose the answer to a push, so Identity can be tested against it."""

import pytest
from support.harness import FakeHarness, context
from support.world import ANA

from deskagent.contracts import CallId, EmployeeId
from deskagent.ports import VerificationOutcomeUnknown


@pytest.mark.parametrize(("call_id", "verified"), [("CALL-PUSH", ANA), ("CALL-DENY", None)])
async def test_lost_push_answer_still_took_effect(call_id: str, verified: str | None) -> None:
    harness = FakeHarness()
    ctx = await harness.start(call_id)
    harness.desk.lose_next_push_answer(CallId(call_id))

    with pytest.raises(VerificationOutcomeUnknown):
        await harness.ports.identity.verify(ctx, EmployeeId(ANA))

    status = await harness.ports.queue.status(context(call_id))
    assert status.verified_employee_id == verified


async def test_push_answer_is_lost_only_once() -> None:
    harness = FakeHarness()
    ctx = await harness.start("CALL-PUSH")
    harness.desk.lose_next_push_answer(CallId("CALL-PUSH"))
    with pytest.raises(VerificationOutcomeUnknown):
        await harness.ports.identity.verify(ctx, EmployeeId(ANA))

    reply = await harness.ports.identity.verify(ctx, EmployeeId(ANA))

    assert reply.employee_id == ANA
