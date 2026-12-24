"""The composition root: the one place that wires adapters to the rest of the app."""

import asyncio
import logging
import random
import sys
import threading
from datetime import datetime
from pathlib import Path
from types import TracebackType
from typing import TextIO

from deskagent.adapters.caller_text import screen_events
from deskagent.adapters.clock import SystemClock
from deskagent.adapters.files import RunFolder, create_run, reopen_run, run_lock
from deskagent.adapters.memory import MemoryStores
from deskagent.adapters.mock_service import service_ports
from deskagent.adapters.no_model import NoModel
from deskagent.adapters.redaction import make_redactor
from deskagent.agents.identity import Identity, Pauses
from deskagent.agents.plugged_in import PluggedInTicket, PluggedInTriage
from deskagent.agents.stand_ins import StandInConversation, StandInCritic
from deskagent.agents.triage_config import load_triage_config
from deskagent.contracts import Agent, QueueId, RunInfo
from deskagent.domain.triage.config import TriageConfig
from deskagent.graph.overlay import Overlays
from deskagent.guardrails.gateway import GuardGateway
from deskagent.observability.json_logging import configure_logging
from deskagent.orchestration.orchestrator import Orchestrator
from deskagent.orchestration.queue_runner import QueueRunner, RunReport, refuse_worked_service
from deskagent.orchestration.recovery import InterruptedCalls
from deskagent.orchestration.team import AgentTeam, CallAgents, CallSetup
from deskagent.policy.book import PolicyBook
from deskagent.policy.files import load_rule_file
from deskagent.policy.loader import load_snapshot
from deskagent.ports import LLMPort, ServicePorts
from deskagent.settings import IdentitySettings, Settings, secret_values


class DeskTeam:
    """The agents built so far. VOI-10 and VOI-14 replace the ones standing in."""

    stand_ins = frozenset({Agent.CONVERSATION, Agent.CRITIC})

    def __init__(self, triage: TriageConfig, llm: LLMPort, identity: IdentitySettings) -> None:
        self._triage = triage
        self._llm = llm
        self._identity = identity

    def for_call(self, setup: CallSetup) -> CallAgents:
        ports_for, book = setup.ports_for, setup.book
        return CallAgents(
            conversation=StandInConversation(ports_for(Agent.CONVERSATION)),
            identity=Identity(
                ports_for(Agent.IDENTITY),
                Pauses(exactly=asyncio.sleep, up_to=_sleep_up_to),
                self._identity,
            ),
            triage=PluggedInTriage(ports_for(Agent.TRIAGE), self._llm, self._triage, book),
            ticket=PluggedInTicket(ports_for(Agent.TICKET), setup.call_id, book),
            critic=StandInCritic(ports_for(Agent.CRITIC)),
        )


async def _sleep_up_to(seconds: float) -> None:
    await asyncio.sleep(random.uniform(0, seconds))


async def work_queue(settings: Settings, folder: Path, *, recover: bool) -> tuple[RunReport, Path]:
    """Works every call and writes the submission. Gives the report and the submission's path."""
    team = DeskTeam(load_triage_config(), NoModel(), settings.identity)
    info = RunInfo(
        service_url=str(settings.service.url),
        mode=settings.mode.value,
        stand_ins=tuple(sorted(team.stand_ins)),
    )
    with run_lock(folder, create=not recover):
        async with service_ports(settings.service) as service:
            if not recover:
                await refuse_worked_service(service.queue, settings.calls.at_once)
            kept = (reopen_run if recover else create_run)(folder, info)
            runner = await make_runner(settings, service, team, kept)
            report = await runner.run(recover=recover)
        return report, kept.write_submission(report.entries)


async def make_runner(
    settings: Settings, service: ServicePorts, team: AgentTeam, kept: RunFolder
) -> QueueRunner:
    rules = load_rule_file()
    snapshot = await load_snapshot(service.policy, rules)
    stores, clock = MemoryStores().ports(), SystemClock()

    def book_for(started_at: datetime) -> PolicyBook:
        return PolicyBook.for_call(snapshot, rules, started_at)

    gateway = GuardGateway(
        service,
        journal=kept.journal,
        traces=stores.traces,
        clock=clock,
        screen_events=screen_events,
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
    )
    interrupted = InterruptedCalls(
        gateway=gateway,
        checkpoints=kept.checkpoints,
        journal=kept.journal,
        records=stores.record_writes,
        clock=clock,
        follow_up=QueueId(rules.handoff_queue),
        security=QueueId(rules.security_queue),
    )
    return QueueRunner(
        queue=service.queue,
        orchestrator=orchestrator,
        interrupted=interrupted,
        checkpoints=kept.checkpoints,
        at_once=settings.calls.at_once,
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
