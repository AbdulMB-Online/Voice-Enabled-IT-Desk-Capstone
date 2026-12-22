import pytest
from support.harness import Harness

from deskagent.contracts import HandoffAction, QueueId, RedactedText, WriteKind
from deskagent.ports import InvalidRequest

TEXT = RedactedText("Identity could not be verified. Please call back.")
HANDOFF = HandoffAction(queue=QueueId("Q-APP-FOLLOWUP"))


@pytest.mark.parametrize("call_id", ["CALL-PUSH", "CALL-LOSTACK"])
async def test_handoff_is_accepted_without_verification_or_delay(
    harness: Harness, call_id: str
) -> None:
    ctx = await harness.start(call_id)

    receipt = await harness.ports.handoffs.hand_off(ctx, HANDOFF, TEXT)

    assert (receipt.kind, receipt.reference) == (WriteKind.HANDOFF, "HND-1")


async def test_handoff_to_an_unknown_queue_is_refused(harness: Harness) -> None:
    ctx = await harness.start("CALL-PUSH")

    with pytest.raises(InvalidRequest):
        await harness.ports.handoffs.hand_off(ctx, HandoffAction(queue=QueueId("Q-NONE")), TEXT)
