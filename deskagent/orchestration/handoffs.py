"""At most one handoff for each queue on a call, and never a second try at an uncertain one.

One that is known never to have left can be tried again when a later need asks for that queue.
One that no queue confirmed is listed for a person.
"""

from deskagent.contracts import (
    Agent,
    CallId,
    CaseType,
    HandedOff,
    HandOff,
    HandoffReason,
    HandoffStep,
    QueueId,
    RedactedText,
    StepKind,
    StepResult,
)
from deskagent.orchestration.handoff_review import HandoffReview
from deskagent.orchestration.step_log import StepLog
from deskagent.ports import GuardedWrites, PortError, ServiceUnreachable, TicketAgent

_SENDS = 2  # the second only when the first is known never to have left


class Handoffs:
    def __init__(
        self, call_id: CallId, writes: GuardedWrites, log: StepLog, review: HandoffReview
    ) -> None:
        self._call_id = call_id
        self._writes = writes
        self._log = log
        self._review = review
        self._made: dict[QueueId, HandedOff] = {}

    def confirmed(self, queue: QueueId) -> bool:
        made = self._made.get(queue)
        return made is not None and made.confirmed

    def holds(self, queue: QueueId) -> bool:
        """Whether another handoff to this queue would be answered with the earlier one."""
        return queue in self._made

    async def through(
        self, ticket: TicketAgent, decision: HandOff, summary: RedactedText | None = None
    ) -> HandedOff:
        """The usual way: Ticket sends what Triage decided."""
        return self._made.get(decision.queue) or await self.made(
            await ticket.hand_off(decision, summary), decision.case_type
        )

    async def direct(
        self,
        queue: QueueId,
        reason: HandoffReason,
        case_type: CaseType,
        summary: RedactedText | None = None,
    ) -> HandedOff:
        """For when an agent has failed. The orchestrator sends it."""
        return self._made.get(queue) or await self.made(
            await self._send(queue, reason, summary), case_type, by=Agent.ORCHESTRATOR
        )

    async def made(
        self, handoff: HandedOff, case_type: CaseType, *, by: Agent = Agent.TICKET
    ) -> HandedOff:
        """What the queue holds now. A later uncertain one never undoes a confirmed one."""
        earlier = self._made.get(handoff.queue)
        kept = earlier if earlier is not None and earlier.confirmed else handoff
        if not kept.never_left:
            self._made[handoff.queue] = kept
        await self._log.add(
            by,
            HandoffStep(kind=StepKind.HANDOFF, queue=handoff.queue),
            result=_result(handoff),
        )
        if kept.confirmed:
            await self._review.confirmed(self._call_id, kept.queue)
        else:
            await self._review.not_confirmed(
                self._call_id,
                kept.queue,
                kept.reason,
                case_type,
                not_received=self._writes.not_received(kept.queue),
            )
        return kept

    async def _send(
        self, queue: QueueId, reason: HandoffReason, summary: RedactedText | None
    ) -> HandedOff:
        for _ in range(_SENDS):
            try:
                receipt = await self._writes.hand_off(queue, reason, summary=summary)
            except ServiceUnreachable:
                continue
            except PortError:
                return HandedOff(queue=queue, reason=reason, receipt=None)
            return HandedOff(queue=queue, reason=reason, receipt=receipt)
        return HandedOff(queue=queue, reason=reason, receipt=None, never_left=True)


def _result(handoff: HandedOff) -> StepResult:
    if handoff.confirmed:
        return StepResult.OK
    return StepResult.FAILED if handoff.never_left else StepResult.UNKNOWN
