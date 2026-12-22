"""Handoffs need no verification and no confirmation, so one can always be made."""

from typing import Protocol

from deskagent.contracts import CallContext, HandoffAction, Receipt, RedactedText


class HandoffWriter(Protocol):
    async def hand_off(
        self, context: CallContext, action: HandoffAction, summary: RedactedText
    ) -> Receipt: ...
