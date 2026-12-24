"""At most one handoff for each queue on a call, and never a second try at an uncertain one."""

from deskagent.contracts import (
    Agent,
    HandedOff,
    HandOff,
    HandoffReason,
    HandoffStep,
    QueueId,
    Receipt,
    StepKind,
    StepResult,
)
from deskagent.orchestration.step_log import StepLog
from deskagent.ports import GuardedWrites, PortError, ServiceUnreachable, TicketAgent

_SENDS = 2  # the second only when the first is known never to have left


class Handoffs:
    def __init__(self, writes: GuardedWrites, log: StepLog) -> None:
        self._writes = writes
        self._log = log
        self._made: dict[QueueId, HandedOff] = {}

    @property
    def confirmed(self) -> bool:
        return any(made.confirmed for made in self._made.values())

    async def through(self, ticket: TicketAgent, decision: HandOff) -> HandedOff:
        """The usual way: Ticket sends what Triage decided."""
        return self._made.get(decision.queue) or await self.made(await ticket.hand_off(decision))

    async def direct(self, queue: QueueId, reason: HandoffReason) -> HandedOff:
        """For when an agent has failed. The orchestrator sends it, with the fixed text."""
        return self._made.get(queue) or await self.made(
            HandedOff(queue=queue, reason=reason, receipt=await self._send(queue, reason)),
            by=Agent.ORCHESTRATOR,
        )

    async def made(self, handoff: HandedOff, *, by: Agent = Agent.TICKET) -> HandedOff:
        """What the queue holds now. A later uncertain one never undoes a confirmed one."""
        earlier = self._made.get(handoff.queue)
        kept = earlier if earlier is not None and earlier.confirmed else handoff
        self._made[handoff.queue] = kept
        await self._log.add(
            by,
            HandoffStep(kind=StepKind.HANDOFF, queue=handoff.queue),
            result=StepResult.OK if handoff.confirmed else StepResult.UNKNOWN,
        )
        return kept

    async def _send(self, queue: QueueId, reason: HandoffReason) -> Receipt | None:
        for _ in range(_SENDS):
            try:
                return await self._writes.hand_off(queue, reason)
            except ServiceUnreachable:
                continue
            except PortError:
                break
        return None
