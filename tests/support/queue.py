"""A whole queue worked over the fake service, which can be stopped and picked up again."""

from collections.abc import Callable
from pathlib import Path

from deskagent.adapters.caller_text import screen_events
from deskagent.adapters.clock import FixedClock
from deskagent.adapters.fake import FakeDesk, fake_ports
from deskagent.adapters.files import create_run, reopen_run
from deskagent.adapters.memory import MemoryStores
from deskagent.agents.citation_config import load_citation_wording
from deskagent.agents.plugged_in import PluggedInTicket
from deskagent.contracts import Agent, CallId, EmployeeId, QueueId
from deskagent.graph.overlay import Overlays
from deskagent.guardrails.gateway import GuardGateway
from deskagent.guardrails.injection_config import load_injection_signs
from deskagent.observability.persistence_report import PersistenceReport
from deskagent.observability.tracer import Tracer
from deskagent.orchestration.handoff_review import HandoffReview
from deskagent.orchestration.orchestrator import Orchestrator
from deskagent.orchestration.queue_runner import QueueRunner, RunReport
from deskagent.orchestration.recovery import InterruptedCalls
from deskagent.orchestration.team import CallAgents, CallSetup
from deskagent.ports import StorePorts
from support.book import real_book
from support.call_agents import (
    SIGNED_IN,
    ScriptedConversation,
    ScriptedCritic,
    ScriptedIdentity,
    ScriptedTeam,
    ScriptedTriage,
    handoff,
    the_facts,
)
from support.calls import WillingCaller, with_security_queue
from support.gateway import STARTED
from support.limits import limits
from support.loader import load_world
from support.resilience import Heard, no_wait
from support.service import resilience_for, service_settings
from support.stores import INFO
from support.timing import ManualTimer, StoppedTimer
from support.world import SCRIPTS, small_dataset

CALLS = tuple(CallId(call) for call in SCRIPTS)


class QueueTest:
    """The desk outlives a crash, as the real service does. The runner and its memory do not."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder / "run"
        self.desk = FakeDesk(load_world(small_dataset()))
        for call_id, script in SCRIPTS.items():
            self.desk.set_caller(CallId(call_id), EmployeeId(script["caller"]))
        with_security_queue(self.desk)
        self.caller = WillingCaller(self.desk)
        self.service = fake_ports(self.desk, self.caller)
        self.desk_queue = self.service.queue  # the fake's own, for a test that replaces it
        self.persistence = PersistenceReport("memory")
        self.overlays = Overlays(self.persistence)
        self.make: Callable[[CallSetup], CallAgents] = self.hands_off
        self.at_once = 4
        self.database: StorePorts | None = None  # outlives a crash. The stores in memory do not
        self.restart()

    def restart(self) -> None:
        """A new process has a breaker of its own, closed, and has waited for nothing yet."""
        self.timer, self.heard = ManualTimer(), Heard()
        settings = service_settings("http://127.0.0.1:8770")
        self.resilience = resilience_for(settings, timer=self.timer, listener=self.heard)

    def hands_off(self, setup: CallSetup) -> CallAgents:
        facts = the_facts().model_copy(update={"call_id": setup.call_id})
        return CallAgents(
            conversation=ScriptedConversation(setup.ports_for(Agent.CONVERSATION), facts),
            identity=ScriptedIdentity(SIGNED_IN),
            triage=ScriptedTriage(handoff()),
            ticket=PluggedInTicket(setup.ports_for(Agent.TICKET), setup.call_id, setup.book),
            critic=ScriptedCritic(setup.ports_for(Agent.CRITIC)),
        )

    async def run(self, *, recover: bool = False) -> RunReport:
        self.run_folder = (reopen_run if recover else create_run)(self.folder, INFO)
        stores = self.database or MemoryStores().ports()
        clock = FixedClock(STARTED)
        checkpoints, journal = self.run_folder.checkpoints, self.run_folder.journal
        review = HandoffReview(self.run_folder.unconfirmed)
        gateway = GuardGateway(
            self.service,
            journal=journal,
            tracer=Tracer(stores.traces, clock),
            persistence=self.persistence,
            screen_events=screen_events,
            resend=no_wait(),
            injection=load_injection_signs(),
        )
        settings = limits(at_once=self.at_once)
        runner = QueueRunner(
            queue=self.service.queue,
            orchestrator=Orchestrator(
                gateway=gateway,
                team=ScriptedTeam(self.make),
                overlays=self.overlays,
                checkpoints=checkpoints,
                records=stores.record_writes,
                review=review,
                tracer=Tracer(stores.traces, clock),
                book_for=real_book,
                settings=settings,
                outage=self.resilience.outage,
                wording=load_citation_wording(),
                timer=StoppedTimer(),
            ),
            interrupted=InterruptedCalls(
                gateway=gateway,
                checkpoints=checkpoints,
                journal=journal,
                records=stores.record_writes,
                kept_before=stores.records,
                review=review,
                tracer=Tracer(stores.traces, clock),
                follow_up=QueueId("Q-APP-FOLLOWUP"),
                security=QueueId("Q-SECOPS"),
                recovery=QueueId("Q-IDENTITY-RECOVERY"),
            ),
            checkpoints=checkpoints,
            at_once=self.at_once,
            outage=self.resilience.outage,
        )
        return await runner.run(recover=recover)

    def handoffs(self) -> list[str]:
        return sorted(write.call_id for write in self.desk.writes if write.kind == "handoff")

    def pushes(self) -> int:
        return sum(self.desk.state(call).attempts for call in CALLS)
