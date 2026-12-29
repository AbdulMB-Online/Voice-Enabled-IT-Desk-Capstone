"""One call worked by the real orchestrator, gateway and Ticket, over the fake service.

Conversation, Identity, Triage and the Critic are scripted, so a test can send the call down
any path.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

from deskagent.adapters.caller_text import screen_events
from deskagent.adapters.clock import FixedClock
from deskagent.adapters.fake import CallerReply, FakeCaller, FakeDesk, fake_ports
from deskagent.adapters.memory import MemoryCheckpoints, MemoryUnconfirmed
from deskagent.agents.citation_config import load_citation_wording
from deskagent.agents.plugged_in import PluggedInTicket
from deskagent.contracts import (
    Agent,
    AgentTurn,
    CallContext,
    CallerEvent,
    CallFacts,
    CallInfo,
    CloseTurn,
    ConfirmActionTurn,
    CriticCode,
    Decision,
    HandOff,
    HangupEvent,
    IdentityResult,
    Queue,
    QueueId,
    ResolutionStep,
    StepKind,
    SubmissionEntry,
)
from deskagent.graph.overlay import Overlays
from deskagent.guardrails.gateway import GuardGateway
from deskagent.guardrails.injection_config import load_injection_signs
from deskagent.observability.tracer import Tracer
from deskagent.orchestration.handoff_review import HandoffReview
from deskagent.orchestration.orchestrator import Orchestrator
from deskagent.orchestration.summaries import SummaryDrafter
from deskagent.orchestration.team import CallAgents, CallSetup
from deskagent.ports import TicketAgent, Timer, UnconfirmedHandoffs
from deskagent.settings import CallSettings
from support.book import real_book
from support.call_agents import (
    SIGNED_IN,
    Answer,
    ScriptedConversation,
    ScriptedCritic,
    ScriptedIdentity,
    ScriptedTeam,
    ScriptedTicket,
    ScriptedTriage,
    Step,
    proceed,
    the_facts,
)
from support.gateway import STARTED, GuardedWorld, speech
from support.limits import limits
from support.resilience import no_wait
from support.service import resilience_for, service_settings
from support.timing import StoppedTimer


class WillingCaller(FakeCaller):
    """Answers every turn, and agrees to every write unless told not to."""

    agrees = True
    hangs_up_after: int | None = None

    async def turn(self, context: CallContext, turn: AgentTurn) -> tuple[CallerEvent, ...]:
        if self.has_spoken(context) and not isinstance(turn, CloseTurn):
            return await super().turn(context, turn)  # what they said late is the reply
        asked = isinstance(turn, ConfirmActionTurn)
        events: tuple[CallerEvent, ...] = (speech("yes" if self.agrees else "no"),)
        if self.hangs_up_after is not None and len(self.turns) >= self.hangs_up_after:
            self._desk.end_call(context.call_id)
            return (HangupEvent(),)
        self.answers(context.call_id, CallerReply(events, agrees=asked and self.agrees))
        return await super().turn(context, turn)


def with_security_queue(desk: FakeDesk) -> None:
    added = (
        Queue(queue_id=QueueId("Q-SECOPS"), name="Security Operations"),
        Queue(queue_id=QueueId("Q-IDENTITY-RECOVERY"), name="Identity Recovery"),
    )
    desk.world = desk.world.model_copy(update={"queues": (*desk.world.queues, *added)})


@dataclass
class Script:
    facts: CallFacts = field(default_factory=the_facts)
    decisions: Sequence[Decision | Exception] = field(default_factory=lambda: (proceed(),))
    steps: Sequence[Step | None] = ()
    identity: IdentityResult | Exception = SIGNED_IN
    urgent_at: dict[int, HandOff] = field(default_factory=dict)
    refusals: Sequence[tuple[CriticCode, ...] | Exception] = ()
    sends: Sequence[Answer] = ()  # Ticket's answers, in place of the real ones


class CallTest:
    def __init__(
        self,
        script: Script | None = None,
        settings: CallSettings | None = None,
        call: str = "CALL-APP",
        **changes: object,
    ) -> None:
        self.script = script or Script(**changes)  # type: ignore[arg-type]
        self.world = GuardedWorld(call)
        self.overlays = Overlays(self.world.persistence)
        self.checkpoints = MemoryCheckpoints()
        self.unconfirmed: UnconfirmedHandoffs = MemoryUnconfirmed()
        self.settings = settings or limits()
        self.team = ScriptedTeam(self._agents)
        self.summaries: SummaryDrafter | None = None
        self.timer: Timer = StoppedTimer()
        with_security_queue(self.world.desk)
        self.caller = WillingCaller(self.world.desk)
        self.service = fake_ports(self.world.desk, self.caller)

    def _agents(self, setup: CallSetup) -> CallAgents:
        script, ports_for = self.script, setup.ports_for
        self.conversation = ScriptedConversation(
            ports_for(Agent.CONVERSATION), script.facts, script.steps
        )
        self.identity = ScriptedIdentity(script.identity)
        self.triage = ScriptedTriage(*script.decisions, urgent_at=script.urgent_at)
        self.critic = ScriptedCritic(ports_for(Agent.CRITIC), *script.refusals)
        ticket: TicketAgent = PluggedInTicket(ports_for(Agent.TICKET), setup.call_id, setup.book)
        if script.sends:
            ticket = ScriptedTicket(ticket, *script.sends)
        return CallAgents(
            conversation=self.conversation,
            identity=self.identity,
            triage=self.triage,
            ticket=ticket,
            critic=self.critic,
        )

    @property
    def orchestrator(self) -> Orchestrator:
        return Orchestrator(
            gateway=GuardGateway(
                self.service,
                journal=self.world.stores.journal,
                tracer=Tracer(self.world.stores.traces, FixedClock(STARTED)),
                persistence=self.world.persistence,
                screen_events=screen_events,
                resend=no_wait(),
                injection=load_injection_signs(),
            ),
            team=self.team,
            overlays=self.overlays,
            checkpoints=self.checkpoints,
            records=self.world.stores.record_writes,
            review=HandoffReview(self.unconfirmed),
            tracer=Tracer(self.world.stores.traces, FixedClock(STARTED)),
            book_for=real_book,
            settings=self.settings,
            outage=resilience_for(service_settings("http://127.0.0.1:8770")).outage,
            wording=load_citation_wording(),
            summaries=self.summaries,
            timer=self.timer,
        )

    @property
    def call(self) -> CallInfo:
        return self.world.desk.calls[self.world.call_id]

    async def work(self) -> SubmissionEntry:
        return await self.orchestrator.work(self.call)

    async def steps(self) -> tuple[ResolutionStep, ...]:
        return await self.world.stores.records.steps_for(self.world.call_id)

    async def kinds(self) -> list[StepKind]:
        return [step.detail.kind for step in await self.steps()]

    @property
    def writes(self) -> list[tuple[str, str]]:
        return [(write.kind.value, write.target) for write in self.world.desk.writes]
