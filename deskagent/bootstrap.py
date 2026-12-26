"""The composition root: the one place that wires adapters to the rest of the app."""

import logging
import sys
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import TracebackType
from typing import TextIO

from deskagent.adapters.caller_text import screen_events
from deskagent.adapters.clock import SystemChance, SystemClock, SystemTimer
from deskagent.adapters.files import RunFolder, create_run, reopen_run, run_lock
from deskagent.adapters.llm.opening import ModelCheck, ModelsNotReady, check_models, open_models
from deskagent.adapters.memory import MemoryStores
from deskagent.adapters.mock_service import service_ports
from deskagent.adapters.redaction import make_redactor
from deskagent.agents.conversation_config import load_settings
from deskagent.agents.identity import Identity
from deskagent.agents.plugged_in import PluggedInTicket, PluggedInTriage
from deskagent.agents.spoken_config import Spoken, load_spoken
from deskagent.agents.stand_ins import StandInCritic
from deskagent.agents.talking import TalkingConversation
from deskagent.agents.triage_config import load_triage_config
from deskagent.contracts import Agent, QueueId, RunInfo
from deskagent.domain.conversation.config import ConversationSettings
from deskagent.domain.triage.config import TriageConfig
from deskagent.graph.overlay import Overlays
from deskagent.guardrails.gateway import GuardGateway
from deskagent.guardrails.injection_config import load_injection_signs
from deskagent.observability.json_logging import configure_logging
from deskagent.observability.model_report import ModelReport, ModelUse
from deskagent.observability.resilience_report import ResilienceReport
from deskagent.orchestration.orchestrator import Orchestrator
from deskagent.orchestration.queue_runner import QueueRunner, RunReport, refuse_worked_service
from deskagent.orchestration.recovery import InterruptedCalls
from deskagent.orchestration.team import AgentTeam, CallAgents, CallSetup
from deskagent.policy.book import PolicyBook
from deskagent.policy.files import load_rule_file
from deskagent.policy.loader import load_snapshot
from deskagent.ports import Clock, LLMPort, ServicePorts, StorePorts
from deskagent.resilience.service import ServiceResilience
from deskagent.settings import Settings, secret_values

__all__ = [
    "Backing",
    "DeskTeam",
    "ModelCheck",
    "ModelsNotReady",
    "Worked",
    "bootstrap",
    "check_models",
    "make_runner",
    "open_backing",
    "work_queue",
]

SERVICE = "service"  # the mock service's name in logs and traces, never its address


@dataclass(frozen=True)
class Backing:
    """What every call shares: the service, what guards it, the stores and the clock."""

    service: ServicePorts
    resilience: ServiceResilience
    stores: StorePorts
    clock: Clock
    listener: ResilienceReport


@dataclass(frozen=True)
class Worked:
    """What a run leaves behind."""

    report: RunReport
    submission: Path
    models: ModelUse


@asynccontextmanager
async def open_backing(settings: Settings) -> AsyncIterator[Backing]:
    """Connects to the service, with its retries and its breaker. Closes when the block ends."""
    stores, clock = MemoryStores().ports(), SystemClock()
    listener = ResilienceReport(stores.traces, clock)
    resilience = ServiceResilience.build(
        SERVICE, settings.service, SystemTimer(), SystemChance(), listener
    )
    async with service_ports(settings.service, resilience) as service:
        yield Backing(service, resilience, stores, clock, listener)


class DeskTeam:
    """The agents built so far. VOI-10 replaces the one standing in."""

    stand_ins = frozenset({Agent.CRITIC})

    def __init__(
        self,
        triage: TriageConfig,
        conversation: ConversationSettings,
        spoken: Spoken,
        llm: LLMPort,
    ) -> None:
        self._triage = triage
        self._conversation = conversation
        self._spoken = spoken
        self._llm = llm

    def for_call(self, setup: CallSetup) -> CallAgents:
        ports_for, book = setup.ports_for, setup.book
        return CallAgents(
            conversation=TalkingConversation(
                ports_for(Agent.CONVERSATION),
                self._llm,
                self._conversation,
                self._spoken,
                self._triage.security,  # the words Triage looks for, so there is one list
            ),
            identity=Identity(ports_for(Agent.IDENTITY)),
            triage=PluggedInTriage(ports_for(Agent.TRIAGE), self._llm, self._triage, book),
            ticket=PluggedInTicket(ports_for(Agent.TICKET), setup.call_id, book),
            critic=StandInCritic(ports_for(Agent.CRITIC)),
        )


async def work_queue(
    settings: Settings, folder: Path, *, recover: bool, record_to: Path | None = None
) -> Worked:
    """Works every call and writes the submission.

    Raises ConfigError or ModelsNotReady, with no call touched, when the models cannot be used.
    """
    info = RunInfo(
        service_url=str(settings.service.url),
        mode=settings.mode.value,
        stand_ins=tuple(sorted(DeskTeam.stand_ins)),
    )
    with run_lock(folder, create=not recover):
        async with open_backing(settings) as backing:
            if not recover:
                await refuse_worked_service(backing.service.queue, settings.calls.at_once)
            models = ModelReport(backing.stores.traces, backing.clock)
            async with open_models(settings, models, backing.listener, record_to=record_to) as llm:
                team = DeskTeam(load_triage_config(), load_settings(), load_spoken(), llm)
                kept = (reopen_run if recover else create_run)(folder, info)
                runner = await make_runner(settings, backing, team, kept)
                report = await runner.run(recover=recover)
        kept.write_model_use(models.use.as_dict())
        return Worked(report, kept.write_submission(report.entries), models.use)


async def make_runner(
    settings: Settings, backing: Backing, team: AgentTeam, kept: RunFolder
) -> QueueRunner:
    service, stores, clock = backing.service, backing.stores, backing.clock
    rules = load_rule_file()
    snapshot = await load_snapshot(service.policy, rules)

    def book_for(started_at: datetime) -> PolicyBook:
        return PolicyBook.for_call(snapshot, rules, started_at)

    gateway = GuardGateway(
        service,
        journal=kept.journal,
        traces=stores.traces,
        clock=clock,
        screen_events=screen_events,
        resend=backing.resilience.resend,
        injection=load_injection_signs(),
    )
    orchestrator = Orchestrator(
        gateway=gateway,
        team=team,
        overlays=Overlays(),
        checkpoints=kept.checkpoints,
        records=stores.record_writes,
        clock=clock,
        book_for=book_for,
        settings=settings.calls,
        outage=backing.resilience.outage,
    )
    interrupted = InterruptedCalls(
        gateway=gateway,
        checkpoints=kept.checkpoints,
        journal=kept.journal,
        records=stores.record_writes,
        clock=clock,
        follow_up=QueueId(rules.handoff_queue),
        security=QueueId(rules.security_queue),
        recovery=QueueId(rules.recovery_queue),
    )
    return QueueRunner(
        queue=service.queue,
        orchestrator=orchestrator,
        interrupted=interrupted,
        checkpoints=kept.checkpoints,
        at_once=settings.calls.at_once,
        outage=backing.resilience.outage,
    )


def bootstrap(settings: Settings, *, stream: TextIO) -> None:
    redact = make_redactor(secret_values(settings))
    configure_logging(level=settings.logging.level, redact=redact, stream=stream)
    _log_uncaught_errors()


def _log_uncaught_errors() -> None:
    """Python prints an uncaught error straight to stderr, which would skip redaction."""
    logger = logging.getLogger("deskagent")

    def on_error(
        kind: type[BaseException], error: BaseException, trace: TracebackType | None
    ) -> None:
        logger.critical("uncaught error", exc_info=(kind, error, trace))

    def on_thread_error(args: threading.ExceptHookArgs) -> None:
        if args.exc_value is not None:
            on_error(args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = on_error
    threading.excepthook = on_thread_error
