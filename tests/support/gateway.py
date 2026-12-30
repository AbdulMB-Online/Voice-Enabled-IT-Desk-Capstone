"""One guarded call over the fake service, for tests of the gateway."""

import asyncio
from collections.abc import Awaitable
from datetime import datetime
from typing import Any

import pytest
from pydantic import SecretStr

from deskagent.adapters.caller_text import screen_events
from deskagent.adapters.clock import FixedClock
from deskagent.adapters.fake import CallerReply, FakeCaller, FakeDesk, fake_ports
from deskagent.adapters.memory import MemoryStores
from deskagent.adapters.memory.journal import MemoryJournal
from deskagent.adapters.memory.outage import Outage
from deskagent.contracts import (
    ActionTarget,
    Agent,
    BlockReason,
    CallContext,
    CallerEvent,
    CallFacts,
    CallId,
    Channel,
    ConfirmableWrite,
    ConfirmActionTurn,
    Confirmation,
    Count,
    CriticVerdict,
    Detail,
    DetailStatus,
    EmployeeId,
    GuardTrace,
    HeardReply,
    Hypothesis,
    Need,
    NoteAction,
    RedactedText,
    SpeechEvent,
    TicketRef,
    WriteKind,
    WriteProposal,
)
from deskagent.guardrails.gateway import GuardGateway
from deskagent.guardrails.injection_config import load_injection_signs
from deskagent.observability.persistence_report import PersistenceReport
from deskagent.observability.tracer import Tracer
from deskagent.ports import AgentPorts, Blocked, IncidentListener, ServicePorts, StorePorts
from deskagent.resilience.resend import ResendWait
from deskagent.settings import BackoffSettings
from support.loader import load_world
from support.timing import ManualTimer, ScriptedChance
from support.world import ANA, small_dataset

STARTED = datetime(2026, 9, 3, 13, 4)
NOTE = NoteAction(ticket_ref=TicketRef("IT-1001"))
TEMPLATES = {"two_days": "Approval takes 2 working days."}
RESEND = BackoffSettings(base_seconds=0.25, cap_seconds=2)


def speech(text: str, *others: str, barge_in: bool = False) -> SpeechEvent:
    heard = tuple(Hypothesis(text=SecretStr(t), confidence=0.9) for t in (text, *others))
    return SpeechEvent(barge_in=barge_in, nbest=heard)


def confirmed(value: Count) -> Detail[Count]:
    return Detail[Count](value=value, status=DetailStatus.CONFIRMED, turn=1)


def _detail(value: object, status: DetailStatus) -> dict[str, object] | None:
    return None if value is None else {"value": value, "status": status, "turn": 1}


def question(action: ConfirmableWrite, say: str = "Shall I do that?") -> ConfirmActionTurn:
    target = ActionTarget(action=action.confirm_action, target=action.target)
    return ConfirmActionTurn(say=say, value=target)


async def blocked(request: Awaitable[object]) -> BlockReason:
    with pytest.raises(Blocked) as stopped:
        await request
    return stopped.value.reason


class PausingJournal(MemoryJournal):
    """Stops inside begin, so a test can change something before the write leaves."""

    def __init__(self) -> None:
        super().__init__(Outage())
        self.reached = asyncio.Event()
        self.go_on = asyncio.Event()

    async def begin(self, call_id: CallId, key: str, kind: WriteKind, target: str) -> None:
        self.reached.set()
        await self.go_on.wait()
        await super().begin(call_id, key, kind, target)


class GuardedWorld:
    """Ana is signed in on CALL-APP unless a test picks another call."""

    def __init__(self, call: str = "CALL-APP", data: dict[str, Any] | None = None) -> None:
        data = data or small_dataset()
        self.call_id = CallId(call)
        self.desk = FakeDesk(load_world(data))
        script = data["scripts"][call]
        self.desk.set_caller(self.call_id, EmployeeId(script["caller"]))
        if script["verify"] == "denied":
            self.desk.deny_push(self.call_id)
        if script["verify"] in ("unavailable", "transient"):
            self.desk.identity_outage(self.call_id, 2 if script["verify"] == "unavailable" else 1)
        if script["lose_ack"]:
            self.desk.lose_next_acknowledgement(self.call_id)
        self.caller = FakeCaller(self.desk)
        self.memory = MemoryStores()
        self.stores: StorePorts = self.memory.ports()
        self.service: ServicePorts = fake_ports(self.desk, self.caller)
        self.persistence = PersistenceReport("memory")
        self.timer = ManualTimer()  # its waits are the pauses before a resend
        self.chance = ScriptedChance()
        self.incidents: IncidentListener | None = None
        self.connect()

    def connect(self) -> None:
        """Build the gateway again, after a test replaces a port in self.service."""
        self.gateway = GuardGateway(
            self.service,
            journal=self.stores.journal,
            tracer=Tracer(self.stores.traces, FixedClock(STARTED)),
            persistence=self.persistence,
            screen_events=screen_events,
            resend=ResendWait(RESEND, self.timer, self.chance),
            injection=load_injection_signs(),
            templates=TEMPLATES,
            incidents=self.incidents,
        )
        self.call = self.gateway.open(self.call_id)

    def ports(self, agent: Agent) -> AgentPorts:
        return self.call.ports_for(agent)

    def context(self, agent: Agent) -> CallContext:
        return CallContext(call_id=self.call_id, client=agent)

    def answers(self, *events: CallerEvent, agrees: bool = False) -> None:
        self.caller.answers(self.call_id, CallerReply(events=events, agrees=agrees))

    async def started(self) -> "GuardedWorld":
        await self.ports(Agent.ORCHESTRATOR).line.start()
        return self

    async def push(self, employee: str = ANA) -> object:
        return await self.ports(Agent.IDENTITY).identity.verify(
            self.context(Agent.IDENTITY), EmployeeId(employee)
        )

    async def facts(
        self,
        revision: int = 1,
        people: int | None = 3,
        status: DetailStatus = DetailStatus.CONFIRMED,
        deadline: str | None = None,
        workspace: str | None = None,
    ) -> CallFacts:
        needs = Need.model_validate(
            {
                "number": 1,
                "statement": "needs help",
                "scope": _detail(people, status),
                "deadline": _detail(deadline, status),
                "resource": _detail(workspace, status),
            }
        )
        facts = CallFacts(
            call_id=self.call_id,
            revision=revision,
            channel=Channel.APP,
            started_at=STARTED,
            needs=(needs,),
        )
        await self.ports(Agent.ORCHESTRATOR).approvals.facts_are(facts)
        return facts

    def proposal(
        self,
        action: ConfirmableWrite = NOTE,
        text: str = "The caller needs this today.",
        revision: int = 1,
    ) -> WriteProposal:
        return WriteProposal(
            call_id=self.call_id,
            need_number=1,
            facts_revision=revision,
            action=action,
            text=RedactedText(text),
        )

    async def ask(self, action: ConfirmableWrite = NOTE) -> HeardReply:
        self.answers(speech("yes please"), agrees=True)
        return await self.ports(Agent.CONVERSATION).line.say(question(action), about=action)

    async def agree(self, action: ConfirmableWrite = NOTE, revision: int = 1) -> None:
        reply = await self.ask(action)
        await self.ports(Agent.ORCHESTRATOR).approvals.caller_answered(
            Confirmation(
                action_fingerprint=action.fingerprint,
                facts_revision=revision,
                agreed=True,
                turn=reply.turn,
            )
        )

    async def review(self, proposal: WriteProposal) -> None:
        await self.ports(Agent.CRITIC).approvals.critic_answered(
            proposal, CriticVerdict(proposal_fingerprint=proposal.fingerprint, approved=True)
        )

    async def approved(
        self, action: ConfirmableWrite = NOTE, text: str = "The caller needs this today."
    ) -> WriteProposal:
        """A write with both approvals, ready to send."""
        proposal = self.proposal(action, text)
        await self.facts()
        await self.agree(action)
        await self.review(proposal)
        return proposal

    async def blocks(self) -> list[tuple[Agent, str, str]]:
        """What the trace says was stopped: who asked, for what, and why."""
        return [
            (event.client, event.detail.guard, event.detail.reason)
            for event in await self.stores.trace_reads.events_for(self.call_id)
            if isinstance(event.detail, GuardTrace)
        ]
