"""Finishes the calls a crash cut short. They are handed off, never started or pushed again."""

from contextlib import suppress

from deskagent.contracts import (
    Agent,
    CallCheckpoint,
    CallId,
    CallStatus,
    CaseType,
    CloseTurn,
    HandoffReason,
    JournalState,
    Outcome,
    QueueId,
    SubmissionEntry,
    WriteKind,
)
from deskagent.domain.call.report import NeedResult, identity_from, submission_entry
from deskagent.guardrails.gateway import GuardGateway
from deskagent.observability.tracer import Tracer
from deskagent.orchestration.handoffs import Handoffs
from deskagent.orchestration.step_log import StepLog
from deskagent.ports import (
    AgentPorts,
    CallNotActive,
    Checkpoints,
    RecordsWriter,
    WriteJournal,
)

GOODBYE = "I am sorry, something went wrong on our side. Please use the support app. Goodbye."


class InterruptedCalls:
    def __init__(
        self,
        *,
        gateway: GuardGateway,
        checkpoints: Checkpoints,
        journal: WriteJournal,
        records: RecordsWriter,
        tracer: Tracer,
        follow_up: QueueId,
        security: QueueId,
        recovery: QueueId,
    ) -> None:
        self._gateway = gateway
        self._checkpoints = checkpoints
        self._journal = journal
        self._records = records
        self._tracer = tracer
        self._follow_up = follow_up
        self._security = security
        self._recovery = recovery

    async def finish(self, status: CallStatus, held: CallCheckpoint | None) -> SubmissionEntry:
        """Raises a PortError when the call could not be finished. It can then be tried again."""
        call_id = status.call_id
        ports = self._gateway.open(call_id).ports_for(Agent.ORCHESTRATOR)
        entry = held.entry if held is not None else None
        if entry is None:
            await self._checkpoints.begin(call_id)
            entry = await self._hand_off(ports, status)
            await self._checkpoints.settle(call_id, entry)
        if not status.ended:
            with suppress(CallNotActive):  # it may have ended by itself in the meantime
                await ports.line.say(CloseTurn(say=GOODBYE))
        await self._checkpoints.close(call_id)
        return entry

    async def _hand_off(self, ports: AgentPorts, status: CallStatus) -> SubmissionEntry:
        owner = await self._handed_to(status.call_id)
        if owner is None and not status.ended:
            log = StepLog(status.call_id, self._records, self._tracer)
            handoffs = Handoffs(ports.writes, log)
            sent = await handoffs.direct(self._follow_up, HandoffReason.DEPENDENCY_DOWN)
            owner = sent.queue if sent.confirmed else None
        security = owner == self._security
        result = NeedResult(
            outcome=Outcome.SECURITY_ESCALATION if security else Outcome.SECURE_HANDOFF,
            case_type=CaseType.SECURITY
            if owner in (self._security, self._recovery)
            else CaseType.SERVICE_REQUEST,
            next_owner=owner or "",
        )
        return submission_entry(status.call_id, identity_from(status), result)

    async def _handed_to(self, call_id: CallId) -> str | None:
        """The queue that confirmed a handoff before the crash, security first. If a handoff may
        have been made but was not confirmed, the gateway finds it in the journal and refuses
        another."""
        confirmed = [
            entry.target
            for entry in await self._journal.entries(call_id)
            if entry.kind is WriteKind.HANDOFF and entry.state is JournalState.COMMITTED
        ]
        if self._security in confirmed:
            return self._security
        return confirmed[0] if confirmed else None
