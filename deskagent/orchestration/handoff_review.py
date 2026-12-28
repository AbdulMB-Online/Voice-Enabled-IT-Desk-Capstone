"""Keeps the list of handoffs a person has to check. It never fails or changes a call."""

import logging

from deskagent.contracts import (
    CallId,
    CaseType,
    HandoffReason,
    QueueId,
)
from deskagent.ports import (
    Delivery,
    PortError,
    UnconfirmedHandoff,
    UnconfirmedHandoffs,
)

_logger = logging.getLogger(__name__)


class HandoffReview:
    def __init__(self, unconfirmed: UnconfirmedHandoffs) -> None:
        self._unconfirmed = unconfirmed

    async def confirmed(self, call_id: CallId, queue: QueueId) -> None:
        try:
            await self._unconfirmed.clear(call_id, queue)
        except PortError:
            _logger.error("could not clear a confirmed handoff", extra={"call_id": call_id})

    async def not_confirmed(
        self,
        call_id: CallId,
        queue: QueueId,
        reason: HandoffReason,
        case_type: CaseType,
        *,
        not_received: bool = False,
    ) -> None:
        """Say `not_received` only when it is certain, or a person may contact the caller twice."""
        delivery = Delivery.NOT_RECEIVED if not_received else Delivery.MAY_HAVE_ARRIVED
        handoff = UnconfirmedHandoff(
            call_id=call_id, queue=queue, reason=reason, case_type=case_type, delivery=delivery
        )
        try:
            await self._unconfirmed.add(handoff)
        except PortError:
            _logger.error("could not list an unconfirmed handoff", extra={"call_id": call_id})
