"""Handoffs no queue is known to have received, kept for a person to check (VOI-11).

Kept through a crash. It holds codes and IDs, never a word the caller said.
"""

from enum import StrEnum
from typing import Protocol, Self

from deskagent.contracts import CallId, CaseType, HandoffReason, QueueId
from deskagent.contracts.base import Contract


class Delivery(StrEnum):
    NOT_RECEIVED = "not_received"  # it never left, or the service refused it
    MAY_HAVE_ARRIVED = "may_have_arrived"  # look in the queue before contacting the caller


class UnconfirmedHandoff(Contract):
    call_id: CallId
    queue: QueueId
    reason: HandoffReason  # why the caller needed a person, not why the handoff failed
    case_type: CaseType
    delivery: Delivery

    def with_later(self, later: Self) -> Self:
        """The first reason stands: a refused resend after a crash says nothing about the caller.
        One that may have arrived stays so, whatever became of a later try."""
        if later.delivery is Delivery.MAY_HAVE_ARRIVED:
            return self.model_copy(update={"delivery": Delivery.MAY_HAVE_ARRIVED})
        return self


class UnconfirmedHandoffs(Protocol):
    """One for each call and queue. A change that could not be kept raises StoreUnavailable, and
    is still known until the process ends."""

    async def add(self, handoff: UnconfirmedHandoff) -> None: ...

    async def clear(self, call_id: CallId, queue: QueueId) -> None:
        """The queue has confirmed one. Nothing happens when none is listed."""
        ...

    async def all(self) -> tuple[UnconfirmedHandoff, ...]: ...
