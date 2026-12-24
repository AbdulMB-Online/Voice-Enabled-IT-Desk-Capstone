"""Finishes the calls a crash cut short. They are handed off, never started or pushed again."""

from contextlib import suppress

from deskagent.contracts import (
    Agent,
    CallCheckpoint,
    CallId,
    CallStatus,
    CaseType,
    Channel,
    CloseTurn,
    HandoffReason,
    IdentityResult,
    JournalState,
    Outcome,
    QueueId,
    SubmissionEntry,
    Verification,
    WriteKind,
)
from deskagent.domain.call.report import NeedResult, submission_entry
from deskagent.guardrails.gateway import GuardGateway
from deskagent.orchestration.handoffs import Handoffs
from deskagent.orchestration.step_log import StepLog
from deskagent.ports import (
    AgentPorts,
    CallNotActive,
    Checkpoints,
    Clock,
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
        clock: Clock,
        follow_up: QueueId,
    ) -> None:
        self._gateway = gateway
        self._checkpoints = checkpoints
        self._journal = journal
        self._records = records
        self._clock = clock
        self._follow_up = follow_up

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
            log = StepLog(status.call_id, self._records, self._clock)
            handoffs = Handoffs(ports.writes, log)
            sent = await handoffs.direct(self._follow_up, HandoffReason.DEPENDENCY_DOWN)
            owner = sent.queue if sent.confirmed else None
        result = NeedResult(
            outcome=Outcome.SECURE_HANDOFF,
            case_type=CaseType.SERVICE_REQUEST,
            next_owner=owner or "",
        )
        return submission_entry(status.call_id, _identity(status), result)

    async def _handed_to(self, call_id: CallId) -> str | None:
        """The queue that confirmed a handoff before the crash. If a handoff may have been
        made but was not confirmed, the gateway finds it in the journal and refuses another."""
        for entry in await self._journal.entries(call_id):
            if entry.kind is WriteKind.HANDOFF and entry.state is JournalState.COMMITTED:
                return entry.target
        return None


def _identity(status: CallStatus) -> IdentityResult | None:
    if status.verified_employee_id is None:
        return None
    signed_in = status.channel is Channel.APP
    return IdentityResult(
        verification=Verification.VERIFIED_SESSION if signed_in else Verification.VERIFIED_PUSH,
        employee_id=status.verified_employee_id,
        attempts=0,
    )
