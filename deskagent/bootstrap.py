"""The composition root: the one place that wires adapters to the rest of the app."""

import logging
import sys
import threading
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from types import TracebackType
from typing import TextIO

from deskagent.adapters.caller_text import screen_events
from deskagent.adapters.clock import SystemChance, SystemClock, SystemTimer
from deskagent.adapters.files import (
    FileBanner,
    MissedHistoryFile,
    RunFolder,
    TraceFile,
    create_run,
    held_history,
    reopen_run,
    run_lock,
    write_traces,
)
from deskagent.adapters.files.atomic import replace_text
from deskagent.adapters.files.possible_incidents import FilePossibleIncidents
from deskagent.adapters.files.run_records import read_run
from deskagent.adapters.live import (
    LiveCaller,
    LiveWords,
    OneCall,
    Pace,
    UnknownCall,
    live_ports,
    read_places,
)
from deskagent.adapters.llm.opening import (
    ModelCheck,
    ModelsNotReady,
    check_models,
    open_models,
    open_one_model,
)
from deskagent.adapters.memory import MemoryStores
from deskagent.adapters.messages import open_messages
from deskagent.adapters.mock_service import service_ports
from deskagent.adapters.phoenix import (
    BreakerLog,
    Loaded,
    Phoenix,
    PhoenixMirror,
    load_run,
    open_phoenix,
)
from deskagent.adapters.postgres import DatabaseNotReady, init_database, open_stores
from deskagent.adapters.redaction import make_redactor
from deskagent.agents.citation_config import load_citation_wording
from deskagent.agents.conversation import Understood
from deskagent.agents.conversation_config import load_settings
from deskagent.agents.critic import Critic
from deskagent.agents.critic_config import load_critic_config
from deskagent.agents.identity import Identity
from deskagent.agents.plugged_in import PluggedInTicket, PluggedInTriage
from deskagent.agents.spoken_config import Spoken, load_spoken
from deskagent.agents.summary import SummaryWriter, load_summary_config
from deskagent.agents.symptom_sorter import SymptomSorter
from deskagent.agents.talking import TalkingConversation
from deskagent.agents.triage_config import load_triage_config
from deskagent.contracts import (
    Agent,
    CallContext,
    CallId,
    ModelRole,
    ModelTrace,
    QueueId,
    RequestContext,
    RunInfo,
)
from deskagent.domain.conversation.config import ConversationSettings
from deskagent.domain.critic.config import CriticConfig
from deskagent.domain.triage.config import TriageConfig
from deskagent.graph.overlay import Overlays
from deskagent.graph.read_through import read_through
from deskagent.guardrails.gateway import GuardGateway
from deskagent.guardrails.injection import InjectionSigns
from deskagent.guardrails.injection_config import load_injection_signs
from deskagent.notifier.names import names_of
from deskagent.notifier.notifier import Notifier
from deskagent.notifier.report import EmailReport
from deskagent.notifier.wording import load_incident_wording
from deskagent.observability.dashboard.config import load_dashboard_config
from deskagent.observability.dashboard.page import render
from deskagent.observability.dashboard.records import Beside, NamedRun, RunRecords
from deskagent.observability.dashboard.summary import summarise
from deskagent.observability.json_logging import configure_logging
from deskagent.observability.model_report import ModelReport, ModelUse
from deskagent.observability.persistence_report import PersistenceReport, RunHistory
from deskagent.observability.phoenix_spans import project_name
from deskagent.observability.resilience_report import ResilienceReport
from deskagent.observability.tracer import Tracer
from deskagent.orchestration.handoff_review import HandoffReview
from deskagent.orchestration.openings import read_openings
from deskagent.orchestration.orchestrator import Orchestrator
from deskagent.orchestration.queue_runner import QueueRunner, RunReport, refuse_worked_service
from deskagent.orchestration.recovery import InterruptedCalls
from deskagent.orchestration.signals import CallSignals, SymptomCodes
from deskagent.orchestration.summaries import SummaryDrafter
from deskagent.orchestration.team import AgentTeam, CallAgents, CallSetup
from deskagent.policy.book import PolicyBook
from deskagent.policy.files import load_rule_file
from deskagent.policy.loader import load_snapshot
from deskagent.ports import (
    Clock,
    IncidentListener,
    LLMPort,
    MessageSender,
    PortError,
    RunFolderError,
    ServicePorts,
    StorePorts,
    StoreUnavailable,
    VoiceLine,
    WriteJournal,
)
from deskagent.resilience.breaker import Breaker
from deskagent.resilience.service import ServiceResilience
from deskagent.settings import (
    CallSettings,
    ConfigError,
    Settings,
    SignalSettings,
    ready_for_live_calls,
    secret_values,
)
from deskagent.settings import load_settings as load_app_settings

__all__ = [
    "Backing",
    "DatabaseNotReady",
    "DeskTeam",
    "ModelCheck",
    "ModelsNotReady",
    "OpenVoice",
    "OpeningsRead",
    "PhoenixUse",
    "UnknownCall",
    "Worked",
    "bootstrap",
    "browser_voice",
    "check_models",
    "init_database",
    "load_into_phoenix",
    "make_runner",
    "open_backing",
    "read_call_openings",
    "work_live_call",
    "work_queue",
]

SERVICE = "service"  # the mock service's name in logs and traces, never its address
CLICKSEND = "clicksend"
PHOENIX = "phoenix"


_CANNOT_ADD_MISSED = (
    "what the database missed could not be added to it, so no call was touched: use --recover "
    "again once it answers"
)
_logger = logging.getLogger(__name__)

_STILL_MISSED = "what the database missed is in the run folder, in missed_history.jsonl"
_REFUSED = "the database refused {count} of the entries in missed_history.jsonl"
_NOT_EXPORTED = "the traces could not be exported when the run ended: they are in the database"
_NO_PHOENIX = (
    "Phoenix does not answer, so traces sent to it are dropped: the run goes on, and its folder "
    "can be loaded afterwards with the phoenix command"
)


@dataclass(frozen=True)
class Missed:
    """What an outage of the database kept out of it, and how to add it after all."""

    file: MissedHistoryFile
    add: Callable[[], Awaitable[int]]  # gives how many it refused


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
    missed: Missed | None  # None without a database
    notifier: Notifier
    phoenix: Phoenix | None = None  # None unless traces are also shown in Phoenix
    mirror: PhoenixMirror | None = None  # sends as the run goes on. None with a database


@dataclass(frozen=True)
class PhoenixUse:
    """What a run sent to Phoenix. `not_sent` is None when even the number is not known."""

    project: str
    sent: int
    not_sent: int | None = 0


@dataclass(frozen=True)
class Worked:
    """What a run leaves behind."""

    report: RunReport
    submission: Path
    models: ModelUse
    history: RunHistory
    unconfirmed: int = 0  # handoffs a person must check, listed in the run folder
    emails: EmailReport | None = None  # about new incidents
    phoenix: PhoenixUse | None = None  # None unless traces are also shown in Phoenix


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
    async with (
        _open_phoenix(settings) as phoenix,
        _open_stores(settings, persistence, phoenix, recover=held is not None) as opened,
    ):
        stores, trace_file, missed, mirror = opened
        tracer = Tracer(stores.traces, clock)
        listener = ResilienceReport(stores.traces, clock)
        resilience = ServiceResilience.build(
            SERVICE, settings.service, SystemTimer(), SystemChance(), listener
        )
        async with (
            service_ports(settings.service, resilience, tracer) as service,
            open_messages(settings.notifier) as sender,
        ):
            reads = read_through(service, stores.graph, stores.graph_writes, tracer)
            notifier = _notifier(settings, sender, reads, listener, clock, persistence.run_id)
            try:
                yield Backing(
                    service=reads,
                    resilience=resilience,
                    stores=stores,
                    clock=clock,
                    listener=listener,
                    tracer=tracer,
                    persistence=persistence,
                    trace_file=trace_file,
                    missed=missed,
                    notifier=notifier,
                    phoenix=phoenix,
                    mirror=mirror,
                )
            finally:
                await notifier.stop()


def _notifier(
    settings: Settings,
    sender: MessageSender,
    service: ServicePorts,
    listener: ResilienceReport,
    clock: Clock,
    run_id: str,
) -> Notifier:
    timer = SystemTimer()
    return Notifier(
        settings=settings.notifier,
        sender=sender,
        names_of=partial(names_of, service.catalog),
        wording=load_incident_wording(),
        breaker=Breaker(CLICKSEND, settings.notifier.breaker, timer, listener),
        timer=timer,
        chance=SystemChance(),
        clock=clock,
        run_id=run_id,
    )


@asynccontextmanager
async def _open_phoenix(settings: Settings) -> AsyncIterator[Phoenix | None]:
    """None unless it is switched on. A Phoenix that does not answer never stops a run."""
    if not settings.phoenix.enabled:
        yield None
        return
    breaker = Breaker(PHOENIX, settings.phoenix.breaker, SystemTimer(), BreakerLog())
    async with open_phoenix(settings.phoenix, breaker) as phoenix:
        if not await phoenix.answers():
            _logger.warning(_NO_PHOENIX)
        yield phoenix


def _project(settings: Settings, run_id: str) -> str:
    return project_name(settings.mode.value, run_id)


@asynccontextmanager
async def _open_stores(
    settings: Settings, persistence: PersistenceReport, phoenix: Phoenix | None, *, recover: bool
) -> AsyncIterator[tuple[StorePorts, TraceFile | None, Missed | None, PhoenixMirror | None]]:
    """The journal in here is not used by a run: its own is in the run folder.

    Without a database the trace file is written as the run goes on, so Phoenix can be sent each
    event with its place in the file. With one, the file is written when the run ends.
    """
    memory = MemoryStores().ports()
    if not settings.database.in_use:
        run_id = persistence.run_id
        mirror = (
            PhoenixMirror(phoenix, settings.phoenix, run_id, _project(settings, run_id))
            if phoenix is not None
            else None
        )
        try:
            with TraceFile(memory.traces, persistence, mirror) as trace_file:
                yield replace(memory, traces=trace_file), trace_file, None, mirror
        finally:
            if mirror is not None:
                await mirror.stop()  # nothing is left, unless the run was cut short
        return
    file = MissedHistoryFile()
    async with open_stores(
        settings.database,
        persistence.run_id,
        _info(settings),
        recover=recover,
        timer=SystemTimer(),
        chance=SystemChance(),
        persistence=persistence,
        missed=file,
    ) as opened:
        yield opened.ports(memory.journal), None, Missed(file, opened.add_missed), None


class DeskTeam:
    """The app's own agents."""

    stand_ins: frozenset[Agent] = frozenset()  # every agent is built

    def __init__(
        self,
        triage: TriageConfig,
        conversation: ConversationSettings,
        spoken: Spoken,
        critic: CriticConfig,
        injection: InjectionSigns,
        llm: LLMPort,
    ) -> None:
        self._triage = triage
        self._conversation = conversation
        self._spoken = spoken
        self._critic = critic
        self._injection = injection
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
                self._injection,  # and the words the gateway looks for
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
            if recover:
                # First of all: a recovered call goes on from the last step the database holds.
                await _add_missed_before(backing, reopen_run(folder, info))
            else:
                await refuse_worked_service(backing.service.queue, settings.calls.at_once)
            async with _open_team(settings, backing, record_to) as (team, models, after):
                kept, report, signals = await _work_calls(
                    settings, backing, team, folder, after, recover=recover
                )
            submission = await _keep_results(backing, kept, report, models, signals)
            phoenix = await _finish_phoenix(settings, backing, folder, report)
        return await _end(backing, kept, report, submission, models, phoenix)


OpenVoice = Callable[[Settings], AbstractAsyncContextManager[VoiceLine]]


async def work_live_call(
    settings: Settings, call_id: CallId, folder: Path, open_voice: OpenVoice
) -> Worked:
    """Works one call with a person on the line, in a new run folder.

    The line is opened last, so nobody is asked to join a call that cannot be worked. Raises
    UnknownCall, and what `work_queue` raises.
    """
    with run_lock(folder, create=True):
        async with open_backing(settings) as backing:
            backing = _with_one_call(backing, call_id)
            await refuse_worked_service(backing.service.queue, settings.calls.at_once)
            async with (
                _open_team(settings, backing) as (team, models, after),
                open_voice(settings) as voice,
            ):
                live, caller = live_backing(settings, backing, voice)
                context = CallContext(call_id=call_id, client=Agent.CONVERSATION)
                await read_places(live.service.catalog, RequestContext(client=Agent.CONVERSATION))
                try:
                    # One call a run: there is never a second to compare it with.
                    alone = replace(after, sorter=None)
                    kept, report, signals = await _work_calls(
                        settings, live, team, folder, alone, recover=False
                    )
                finally:
                    await caller.leave(context)
            submission = await _keep_results(backing, kept, report, models, signals)
            phoenix = await _finish_phoenix(settings, backing, folder, report)
        return await _end(backing, kept, report, submission, models, phoenix)


@asynccontextmanager
async def browser_voice(
    settings: Settings, invite: Callable[[str], None]
) -> AsyncIterator[VoiceLine]:
    """A person at the microphone of a browser page on this computer, once they have joined.

    `invite` is given the address of the page.
    """
    ready_for_live_calls(settings)
    try:
        from deskagent.adapters.voice.browser import open_line  # optional, and large
    except ImportError:
        raise ConfigError("the voice packages are not installed: uv sync --group voice") from None
    async with open_line(settings.voice, load_spoken().live.speech_lost, invite) as line:
        yield line


def _with_one_call(backing: Backing, call_id: CallId) -> Backing:
    queue = OneCall(backing.service.queue, call_id)
    return replace(backing, service=replace(backing.service, queue=queue))


def live_backing(
    settings: Settings, backing: Backing, voice: VoiceLine
) -> tuple[Backing, LiveCaller]:
    """The same backing, with a person in place of the service's own caller."""
    spoken, pace = load_spoken(), settings.voice.pace
    service, caller = live_ports(
        backing.service,
        voice,
        backing.tracer,
        SystemTimer(),
        LiveWords(
            greeting=spoken.live.greeting,
            app_offer=spoken.app_offer,
            app_replies=load_settings().app_reply_words,
            holding=spoken.live.holding,
            still_holding=spoken.live.still_holding,
        ),
        Pace(
            answer=pace.answer_seconds,
            step=pace.step_seconds,
            holding=pace.holding_seconds,
            still_holding=pace.still_holding_seconds,
            repeats=settings.voice.question_repeats,
        ),
    )
    return replace(backing, service=service), caller


@dataclass(frozen=True)
class _AfterCall:
    """The models asked about a call once it is closed. None leaves that work out."""

    summaries: SummaryDrafter | None
    sorter: SymptomCodes | None


@asynccontextmanager
async def _open_team(
    settings: Settings, backing: Backing, record_to: Path | None = None
) -> AsyncIterator[tuple[DeskTeam, ModelReport, _AfterCall]]:
    # Phoenix is shown the text of each request. The traces, and so the run folder, never are.
    texts = backing.mirror if settings.phoenix.model_text else None
    models = ModelReport(backing.stores.traces, backing.clock, texts)
    async with open_models(settings, models, backing.listener, record_to=record_to) as llm:
        team = DeskTeam(
            load_triage_config(),
            load_settings(),
            load_spoken(),
            load_critic_config(),
            load_injection_signs(),
            llm,
        )
        after = _AfterCall(
            summary_drafter(settings.calls, llm), symptom_sorter(settings.signals, llm)
        )
        yield team, models, after


async def _work_calls(
    settings: Settings,
    backing: Backing,
    team: AgentTeam,
    folder: Path,
    after: _AfterCall,
    *,
    recover: bool,
) -> tuple[RunFolder, RunReport, CallSignals | None]:
    kept = (reopen_run if recover else create_run)(folder, _info(settings))
    kept.write_history(backing.persistence.history(finished=False))
    if backing.trace_file is not None:
        backing.trace_file.start(kept.traces)
    if backing.mirror is not None:
        # After the trace file is started: a recovered call's span covers what it did before.
        kept = replace(kept, checkpoints=await backing.mirror.following(kept.checkpoints))
    if backing.missed is not None:
        backing.missed.file.start(kept.missed_history)
    signals = call_signals(settings.signals, backing, kept, after.sorter)
    runner = await make_runner(settings, backing, team, kept, after.summaries, signals)
    return kept, await runner.run(recover=recover), signals


async def _keep_results(
    backing: Backing,
    kept: RunFolder,
    report: RunReport,
    models: ModelReport,
    signals: CallSignals | None,
) -> Path:
    """The result first: nothing about the history may cost a run its submission."""
    kept.write_model_use(models.use.as_dict())
    submission = kept.write_submission(report.entries)
    await backing.notifier.finish()
    if backing.missed is not None:
        await _add_missed_after(backing.missed, backing.persistence)
        if signals is not None:
            await signals.refresh()
        await _export_traces(backing, kept)
    return submission


async def _finish_phoenix(
    settings: Settings, backing: Backing, folder: Path, report: RunReport
) -> PhoenixUse | None:
    """Sends what is left, for a while. Whatever Phoenix does, the run's results stand."""
    project = _project(settings, backing.persistence.run_id)
    if backing.mirror is not None:
        if not report.unfinished:
            backing.mirror.completed()  # no recovery can add to this run any more
        sent = await backing.mirror.finish()
        return PhoenixUse(project, sent.sent, sent.dropped)
    if backing.phoenix is None:
        return None
    try:
        # With a database the folder has its traces only now, so they are loaded from it.
        loaded = await load_run(
            backing.phoenix,
            settings.phoenix.batch_spans,
            folder,
            complete=not report.unfinished,
        )
    except (PortError, RunFolderError):
        return PhoenixUse(project, 0, None)
    return PhoenixUse(project, loaded.spans)


async def _end(
    backing: Backing,
    kept: RunFolder,
    report: RunReport,
    submission: Path,
    models: ModelReport,
    phoenix: PhoenixUse | None = None,
) -> Worked:
    """Once the stores are closed, so what was lost while closing them counts too."""
    history = backing.persistence.history(finished=True)
    kept.write_history(history)
    to_check = len(await kept.unconfirmed.all())
    emails = EmailReport.of(await kept.outbox.all(), real=backing.notifier.real)
    return Worked(report, submission, models.use, history, to_check, emails, phoenix)


async def load_into_phoenix(folder: Path, checker_report: Path | None = None) -> tuple[Loaded, str]:
    """Loads a run's folder into Phoenix, and gives the address to see it at.

    The run's own mode and service are used, so nothing but the folder has to be named. Raises
    RunFolderError or ConfigError before anything is sent, and a PortError when Phoenix does not
    take the traces. It can be run again.
    """
    info = read_run(folder).info
    settings: Settings = load_app_settings(mode=info.mode, service_url=info.service_url)
    breaker = Breaker(PHOENIX, settings.phoenix.breaker, SystemTimer(), BreakerLog())
    async with open_phoenix(settings.phoenix, breaker) as phoenix:
        loaded = await load_run(phoenix, settings.phoenix.batch_spans, folder, checker_report)
    return loaded, str(settings.phoenix.url)


def _history_to_go_on_with(settings: Settings, folder: Path) -> RunHistory:
    held = held_history(folder)
    if held.storage == "memory" and settings.database.in_use:
        # The export would replace the traces already in the run folder.
        raise RunFolderError(
            "this run began without a database, so finish it without one: unset DESK_DATABASE__URL "
            "and DESK_DATABASE__TRACE_READER_URL"
        )
    return held


async def _add_missed_before(backing: Backing, kept: RunFolder) -> None:
    if backing.missed is None:
        return
    backing.missed.file.start(kept.missed_history)
    try:
        await backing.missed.add()
    except StoreUnavailable:
        raise DatabaseNotReady(_CANNOT_ADD_MISSED) from None


async def _add_missed_after(missed: Missed, persistence: PersistenceReport) -> None:
    try:
        refused = await missed.add()
    except StoreUnavailable:
        persistence.left_to_finish(_STILL_MISSED)
        return
    if refused:
        persistence.left_to_finish(_REFUSED.format(count=refused))


async def _export_traces(backing: Backing, kept: RunFolder) -> None:
    """In the order they happened: those an outage kept out were added last."""
    try:
        events = await backing.stores.trace_reads.all_events()
        write_traces(kept.traces, sorted(events, key=lambda event: event.at))
    except StoreUnavailable:
        backing.persistence.left_to_finish(_NOT_EXPORTED)


@dataclass(frozen=True)
class OpeningsRead:
    """What one model made of every opening."""

    calls: Mapping[CallId, Understood | None]
    models: ModelUse
    late: int  # answers that a call would not have waited for


async def read_call_openings(settings: Settings, place: int, recordings: Path) -> OpeningsRead:
    """Reads each opening with one of Conversation's models, by its place in the list.

    A live run asks only for what is not in the folder yet, and keeps the answers there. The
    call records stay in memory, whichever database is configured.
    """
    in_memory = settings.database.model_copy(update={"url": None, "trace_reader_url": None})
    settings = settings.model_copy(update={"database": in_memory})
    role = ModelRole.CONVERSATION
    async with open_backing(settings) as backing:
        queue, stores = backing.service.queue, backing.stores
        await refuse_worked_service(queue, settings.calls.at_once)
        models = ModelReport(stores.traces, backing.clock)
        async with open_one_model(
            settings, role, place, models, backing.listener, recordings
        ) as llm:
            calls = await read_openings(
                queue,
                _gateway(backing, stores.journal),
                llm,
                load_settings(),
                settings.calls.at_once,
            )
        allowed = 1000 * settings.models.roles.of(role).seconds_for(place)
        took = [
            event.duration_ms or 0
            for event in await stores.trace_reads.all_events()
            if isinstance(event.detail, ModelTrace) and event.detail.model is not None
        ]
    return OpeningsRead(calls, models.use, sum(each > allowed for each in took))


def read_beside(live_calls: Sequence[Path], compared: Sequence[Path]) -> Beside:
    """Folders of live calls, and folders the harness made. One that holds no run is left out,
    and the page says so."""
    spoken = [(_run_name(each), _run_of_harness(each, each)) for each in live_calls]
    others = [(_run_name(each), _run_of_harness(each, each / "run")) for each in compared]
    missing = [name for name, run in (*spoken, *others) if run is None]
    problems = [f"{name}: {said}" for name, run in spoken if run for said in run.problems]
    if missing:
        problems.append(f"Left out, as no run was found there: {', '.join(missing)}.")
    return Beside(
        live_calls=tuple(run for _, run in spoken if run is not None),
        compared=tuple(NamedRun(name, run) for name, run in others if run is not None),
        problems=tuple(problems),
    )


def _run_of_harness(folder: Path, run: Path) -> RunRecords | None:
    """With the checker's report and the service's state file, when the folder has them."""
    report, state = folder / "report.json", folder / "state.sqlite"
    try:
        return read_run(
            run,
            checker_report=report if report.exists() else None,
            service_state=state if state.exists() else None,
        )
    except RunFolderError:
        return None


def _run_name(folder: Path) -> str:
    """The harness keeps each run in a folder named `run`, so the one around it has the name."""
    whole = folder.resolve()
    return whole.parent.name if whole.name == "run" else whole.name


def write_dashboard(
    folder: Path,
    page: Path,
    checker_report: Path | None = None,
    *,
    service_state: Path | None = None,
    live_calls: Sequence[Path] = (),
    compared: Sequence[Path] = (),
    watched: bool = False,
) -> bool:
    """Whether the run is finished. Raises RunFolderError for no run, and OSError.

    The other folders are read each time, as the run is: a watch shows what they hold now."""
    run = read_run(folder, checker_report=checker_report, service_state=service_state)
    beside = read_beside(live_calls, compared)
    problems = (*run.problems, *beside.problems)
    run = replace(run, live_calls=beside.live_calls, problems=problems)
    config = load_dashboard_config()
    finished = run.history is not None and run.history.finished
    reload_seconds = config.watch_seconds if watched and not finished else None
    summary = summarise(run, config, name=_run_name(folder), compared=beside.compared)
    replace_text(page, render(summary, reload_seconds=reload_seconds))
    return finished


async def watch_dashboard(
    folder: Path,
    page: Path,
    checker_report: Path | None = None,
    *,
    service_state: Path | None = None,
    live_calls: Sequence[Path] = (),
    compared: Sequence[Path] = (),
) -> None:
    """Until the run ends. A run that was cut short never does, so then it is stopped by hand."""
    timer = SystemTimer()
    while not write_dashboard(
        folder,
        page,
        checker_report,
        service_state=service_state,
        live_calls=live_calls,
        compared=compared,
        watched=True,
    ):
        await timer.sleep(load_dashboard_config().watch_seconds)


def _gateway(
    backing: Backing, journal: WriteJournal, incidents: IncidentListener | None = None
) -> GuardGateway:
    return GuardGateway(
        backing.service,
        journal=journal,
        tracer=backing.tracer,
        persistence=backing.persistence,
        screen_events=screen_events,
        resend=backing.resilience.resend,
        injection=load_injection_signs(),
        incidents=incidents,
    )


def symptom_sorter(signals: SignalSettings, llm: LLMPort) -> SymptomCodes | None:
    """None compares no faults across calls."""
    if signals.mode == "off":
        return None
    return SymptomSorter(llm, load_triage_config())


def call_signals(
    settings: SignalSettings, backing: Backing, kept: RunFolder, sorter: SymptomCodes | None
) -> CallSignals | None:
    if sorter is None:
        return None
    try:
        found = FilePossibleIncidents(kept.possible_incidents)
    except StoreUnavailable:  # it only advises, so no run stops for it
        _logger.warning("possible incidents cannot be written, so faults are not compared")
        return None
    return CallSignals(
        sorter=sorter,
        reader=backing.stores.records,
        writer=backing.stores.record_writes,
        found=found,
        window=timedelta(hours=settings.window_hours),
        minimum=settings.minimum_calls,
    )


def summary_drafter(calls: CallSettings, llm: LLMPort) -> SummaryDrafter | None:
    """None keeps every call summary as code wrote it."""
    return SummaryWriter(llm, load_summary_config()) if calls.model_summary else None


async def make_runner(
    settings: Settings,
    backing: Backing,
    team: AgentTeam,
    kept: RunFolder,
    summaries: SummaryDrafter | None = None,
    signals: CallSignals | None = None,
) -> QueueRunner:
    service, stores = backing.service, backing.stores
    rules = load_rule_file()
    snapshot = await load_snapshot(service.policy, rules)

    def book_for(started_at: datetime) -> PolicyBook:
        return PolicyBook.for_call(snapshot, rules, started_at)

    await backing.notifier.start(kept.outbox, FileBanner(kept.banner))
    gateway = _gateway(backing, kept.journal, backing.notifier)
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
        wording=load_citation_wording(),
        summaries=summaries,
        signals=signals,
        timer=SystemTimer(),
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
