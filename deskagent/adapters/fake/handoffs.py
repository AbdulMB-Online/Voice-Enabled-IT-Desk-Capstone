"""Handoffs need no verification, and their acknowledgement is never lost."""

from deskagent.adapters.fake.desk import FakeDesk
from deskagent.contracts import CallContext, HandoffAction, Receipt, RedactedText
from deskagent.ports import InvalidRequest


class FakeHandoffs:
    def __init__(self, desk: FakeDesk) -> None:
        self._desk = desk

    async def hand_off(
        self, context: CallContext, action: HandoffAction, summary: RedactedText
    ) -> Receipt:
        self._desk.active_call(context)
        if action.queue not in {queue.queue_id for queue in self._desk.world.queues}:
            raise InvalidRequest
        return self._desk.commit(context, action, summary)
