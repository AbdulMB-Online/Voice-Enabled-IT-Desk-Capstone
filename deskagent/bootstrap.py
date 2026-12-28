"""The composition root: the one place that wires adapters to the rest of the app."""

import logging
import sys
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from types import TracebackType
from typing import TextIO

from deskagent.adapters.caller_text import screen_events
from deskagent.adapters.clock import SystemChance, SystemClock, SystemTimer
from deskagent.adapters.files import (
    RunFolder,
    TraceFile,
    create_run,
    held_history,
    reopen_run,
    run_lock,
    write_traces,
)
from deskagent.adapters.llm.opening import ModelCheck, ModelsNotReady, check_models, open_models
from deskagent.adapters.memory import MemoryStores
from deskagent.adapters.mock_service import service_ports
from deskagent.adapters.postgres import DatabaseNotReady, init_database, open_stores
from deskagent.adapters.redaction import make_redactor
from deskagent.agents.conversation_config import load_settings
from deskagent.agents.critic import Critic
from deskagent.agents.critic_config import load_critic_config
from deskagent.agents.identity import Identity
from deskagent.agents.plugged_in import PluggedInTicket, PluggedInTriage
from deskagent.agents.spoken_config import Spoken, load_spoken
from deskagent.agents.talking import TalkingConversation
from deskagent.agents.triage_config import load_triage_config
from deskagent.contracts import Agent, QueueId, RunInfo
from deskagent.domain.conversation.config import ConversationSettings
from deskagent.domain.critic.config import CriticConfig
from deskagent.domain.triage.config import TriageConfig
from deskagent.graph.overlay import Overlays
from deskagent.graph.read_through import read_through
from deskagent.guardrails.gateway import GuardGateway
from deskagent.observability.json_logging import configure_logging
from deskagent.observability.model_report import ModelReport, ModelUse
from deskagent.observability.persistence_report import PersistenceReport, RunHistory
from deskagent.observability.resilience_report import ResilienceReport
from deskagent.observability.tracer import Tracer
from deskagent.orchestration.handoff_review import HandoffReview
from deskagent.orchestration.orchestrator import Orchestrator
from deskagent.orchestration.queue_runner import QueueRunner, RunReport, refuse_worked_service
from deskagent.orchestration.recovery import InterruptedCalls
from deskagent.orchestration.team import AgentTeam, CallAgents, CallSetup
from deskagent.policy.book import PolicyBook
from deskagent.policy.files import load_rule_file
from deskagent.policy.loader import load_snapshot
from deskagent.ports import (
    Clock,
    LLMPort,
    RunFolderError,
    ServicePorts,
    StorePorts,
    StoreUnavailable,
)
from deskagent.resilience.service import ServiceResilience
from deskagent.settings import Settings, secret_values

__all__ = [
    "Backing",
    "DatabaseNotReady",
    "DeskTeam",
    "ModelCheck",
    "ModelsNotReady",
    "Worked",
    "bootstrap",
    "check_models",
    "init_database",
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
    tracer: Tracer
    persistence: PersistenceReport
    trace_file: TraceFile | None  # None when a database keeps the traces until the export


@dataclass(frozen=True)
class Worked:
    """What a run leaves behind."""

    report: RunReport
    submission: Path
    models: ModelUse
    history: RunHistory
    unconfirmed: int = 0  # handoffs a person must check, listed in the run folder


@asynccontextmanager
async def open_backing(
    settings: Settings, held: RunHistory | None = None
) -> AsyncIterator[Backing]:
    """Opens the stores, then connects to the service, with its retries and its breaker.

    `held` is the history of a run to recover. Raises DatabaseNotReady when a database is
    configured and cannot be used.
    """
    persistence = PersistenceReport("postgres" if settings.database.in_use else "memory", held)
    clock = SystemClock()
    async with _open_stores(settings, persistence, recover=held is not None) as opened:
        stores, trace_file = opened
        tracer = Tracer(stores.traces, clock)
        listener = ResilienceReport(stores.traces, clock)
        resilience = ServiceResilience.build(
            SERVICE, settings.service, SystemTimer(), SystemChance(), listener
        )
        async with service_ports(settings.service, resilience, tracer) as service:
            yield Backing(
                service=read_through(service, stores.graph, stores.graph_writes, tracer),
                resilience=resilience,
                stores=stores,
                clock=clock,
                listener=listener,
                tracer=tracer,
                persistence=persistence,
                trace_file=trace_file,
            )


@asynccontextmanager
async def _open_stores(
    settings: Settings, persistence: PersistenceReport, *, recover: bool
) -> AsyncIterator[tuple[StorePorts, TraceFile | None]]:
    """The journal in here is not used by a run: its own is in the run folder."""
    memory = MemoryStores().ports()
    if not settings.database.in_use:
        with TraceFile(memory.traces, persistence) as trace_file:
            yield replace(memory, traces=trace_file), trace_file
        return
    async with open_stores(
        settings.database,
        persistence.run_id,
        _info(settings),
        recover=recover,
        timer=SystemTimer(),
        chance=SystemChance(),
        persistence=persistence,
    ) as opened:
        yield opened.ports(memory.journal), None


class DeskTeam:
    """The app's own agents."""

    stand_ins: frozenset[Agent] = frozenset()  # every agent is built

    def __init__(
        self,
        triage: TriageConfig,
        conversation: ConversationSettings,
        spoken: Spoken,
        critic: CriticConfig,
        llm: LLMPort,
    ) -> None:
        self._triage = triage
        self._conversation = conversation
        self._spoken = spoken
        self._critic = critic
        self._llm = llm

    def for_call(self, setup: CallSetup) -> CallAgents:
        ports_for, book = setup.ports_for, setup.book
        return CallAgents(
            conversation=TalkingConversation(
                ports_for(Agent.CONVERSATION), self._llm, self._conversation, self._spoken
            ),
            identity=Identity(ports_for(Agent.IDENTITY)),
            triage=PluggedInTriage(ports_for(Agent.TRIAGE), self._llm, self._triage, book),
            ticket=PluggedInTicket(ports_for(Agent.TICKET), setup.call_id, book),
            critic=Critic(ports_for(Agent.CRITIC), self._llm, self._critic, book),
        )


def _info(settings: Settings) -> RunInfo:
    return RunInfo(
        service_url=str(settings.service.url),
        mode=settings.mode.value,
        stand_ins=tuple(sorted(DeskTeam.stand_ins)),
    )


async def work_queue(
    settings: Settings, folder: Path, *, recover: bool, record_to: Path | None = None
) -> Worked:
    """Works every call and writes the submission.

    Raises ConfigError, ModelsNotReady or DatabaseNotReady, with no call touched, when the models
    or the configured database cannot be used.
    """
    info = _info(settings)
    with run_lock(folder, create=not recover):
        held = _history_to_go_on_with(settings, folder) if recover else None
        async with open_backing(settings, held) as backing:
            if not recover:
                await refuse_worked_service(backing.service.queue, settings.calls.at_once)
            models = ModelReport(backing.stores.traces, backing.clock)
            async with open_models(settings, models, backing.listener, record_to=record_to) as llm:
                team = DeskTeam(
                    load_triage_config(), load_settings(), load_spoken(), load_critic_config(), llm
                )
                kept = (reopen_run if recover else create_run)(folder, info)
                kept.write_history(backing.persistence.history(finished=False))
                if backing.trace_file is not None:
                    backing.trace_file.start(kept.traces)
                runner = await make_runner(settings, backing, team, kept)
                report = await runner.run(recover=recover)
            # The result first: nothing about the history may cost a run its submission.
            kept.write_model_use(models.use.as_dict())
            submission = kept.write_submission(report.entries)
            if backing.trace_file is None:
                await _export_traces(backing, kept)
        history = backing.persistence.history(finished=True)
        kept.write_history(history)
        to_check = len(await kept.unconfirmed.all())
        return Worked(report, submission, models.use, history, to_check)


def _history_to_go_on_with(settings: Settings, folder: Path) -> RunHistory:
    held = held_history(folder)
    if held.storage == "memory" and settings.database.in_use:
        # The export would replace the traces already in the run folder.
        raise RunFolderError(
            "this run began without a database, so finish it without one: unset DESK_DATABASE__URL "
            "and DESK_DATABASE__TRACE_READER_URL"
        )
    return held


async def _export_traces(backing: Backing, kept: RunFolder) -> None:
    try:
        write_traces(kept.traces, await backing.stores.trace_reads.all_events())
    except StoreUnavailable:
        backing.persistence.note(
            "the traces could not be exported when the run ended: they are in the database"
        )


async def make_runner(
    settings: Settings, backing: Backing, team: AgentTeam, kept: RunFolder
) -> QueueRunner:
    service, stores = backing.service, backing.stores
    rules = load_rule_file()
    snapshot = await load_snapshot(service.policy, rules)

    def book_for(started_at: datetime) -> PolicyBook:
        return PolicyBook.for_call(snapshot, rules, started_at)

    gateway = GuardGateway(
        service,
        journal=kept.journal,
        tracer=backing.tracer,
        persistence=backing.persistence,
        screen_events=screen_events,
        resend=backing.resilience.resend,
    )
    review = HandoffReview(kept.unconfirmed)
    orchestrator = Orchestrator(
        gateway=gateway,
        team=team,
        overlays=Overlays(backing.persistence),
        checkpoints=kept.checkpoints,
        records=stores.record_writes,
        review=review,
        tracer=backing.tracer,
        book_for=book_for,
        settings=settings.calls,
        outage=backing.resilience.outage,
    )
    interrupted = InterruptedCalls(
        gateway=gateway,
        checkpoints=kept.checkpoints,
        journal=kept.journal,
        records=stores.record_writes,
        kept_before=stores.records,
        review=review,
        tracer=backing.tracer,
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
