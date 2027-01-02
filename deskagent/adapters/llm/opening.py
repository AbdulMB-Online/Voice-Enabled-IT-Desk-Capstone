"""Opens the models for a run: recorded answers offline, and otherwise both clouds, checked first.

The check sends each model one tiny request. A run stops before its first call if some role has
no model that answers.
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx2
from pydantic import ValidationError

from deskagent.adapters.clock import SystemChance, SystemTimer
from deskagent.adapters.llm.azure_openai import AzureProvider, azure_client
from deskagent.adapters.llm.bedrock import BedrockProvider, bedrock_client
from deskagent.adapters.llm.bedrock_openai import (
    BedrockOpenAIProvider,
    bedrock_openai_client,
    is_openai,
)
from deskagent.adapters.llm.cloud import cloud_http
from deskagent.adapters.llm.fallback import Candidate, FallbackLLM, RolePlan
from deskagent.adapters.llm.prompt_book import PromptBook
from deskagent.adapters.llm.provider import (
    ModelProvider,
    ModelRequest,
    ProviderFailure,
    ReplyUnusable,
    ask_within,
)
from deskagent.adapters.llm.recordings import (
    RecordedLLM,
    Recorder,
    Recording,
    RecordingLLM,
    load_recordings,
)
from deskagent.adapters.llm.reply_schema import strict_schema
from deskagent.adapters.llm.requests import RequestBook
from deskagent.contracts import Contract, ModelRole
from deskagent.observability.model_report import ModelReport
from deskagent.ports import LLMPort
from deskagent.resilience.breaker import Breaker
from deskagent.resilience.cooldown import Cooldown
from deskagent.resilience.events import ResilienceListener
from deskagent.settings import (
    ConfigError,
    Effort,
    Mode,
    ModelsSettings,
    Provider,
    Settings,
)

READY_PROMPT = "ready"
_READY_TOKENS = 1000  # what the model thinks counts too

_logger = logging.getLogger(__name__)


class ModelsNotReady(Exception):
    """A role has no working model, so no call was touched. The message is safe to print."""


class _Ready(Contract):
    ready: bool


@dataclass(frozen=True)
class ModelCheck:
    """Each model's name with what went wrong, or None if it answered."""

    problems: Mapping[str, str | None]
    roles_without_a_model: tuple[ModelRole, ...]


@dataclass(frozen=True)
class _Model:
    name: str
    provider: ModelProvider


_Models = Mapping[tuple[Provider, str], _Model]


@asynccontextmanager
async def open_models(
    settings: Settings,
    report: ModelReport,
    listener: ResilienceListener,
    *,
    record_to: Path | None = None,
) -> AsyncIterator[LLMPort]:
    """Raises ConfigError or ModelsNotReady when the run should not start."""
    prompts = PromptBook.load()
    if settings.mode is Mode.OFFLINE:
        if record_to is not None:
            raise ConfigError("an offline run asks no model, so there is nothing to record")
        recordings = load_recordings(settings.models.recordings_folder)
        yield RecordedLLM(RequestBook(prompts), recordings, report)
        return
    recorder = None if record_to is None else _recorder(record_to)
    async with _connected(settings) as models:
        _require_a_model_for_each_role(await _check(settings, models, prompts))
        yield _fallback(settings, models, prompts, report, listener, recorder)


@asynccontextmanager
async def open_one_model(
    settings: Settings,
    role: ModelRole,
    place: int,
    report: ModelReport,
    listener: ResilienceListener,
    folder: Path,
) -> AsyncIterator[LLMPort]:
    """One of a role's models, never its backup, and only for what is not in the folder yet.

    Raises ConfigError or ModelsNotReady when the model cannot be used.
    """
    prompts = PromptBook.load()
    chosen = settings.models.roles.of(role).models[place]
    name = model_name(settings, chosen.provider, chosen.model)
    held = dict(load_recordings(folder, model=name))
    replay = RecordedLLM(RequestBook(prompts), held, report)
    if settings.mode is Mode.OFFLINE:
        yield replay
        return
    recorder = _recorder(folder, held)
    async with _connected(settings, [(chosen.provider, chosen.model)]) as models:
        (model,) = models.values()
        await _require(settings, model, prompts)
        rules, timer = settings.models, SystemTimer()
        plan = RolePlan(
            candidates=(_candidate(rules, model, chosen.effort, timer, listener),),
            deadline_seconds=rules.recording.deadline_seconds,
            reserve_seconds=0.0,
            shortest_try_seconds=rules.shortest_try_seconds,
            attempts=rules.recording.attempts,
            max_output_tokens=rules.roles.of(role).max_output_tokens,
        )
        asked = FallbackLLM(
            requests=RequestBook(prompts),
            plans={role: plan},
            backoff=rules.backoff,
            timer=timer,
            chance=SystemChance(),
            report=report,
            listener=listener,
            recorder=recorder,
        )
        yield RecordingLLM(RequestBook(prompts), held, replay, asked)


async def check_models(settings: Settings) -> ModelCheck:
    if settings.mode is Mode.OFFLINE:
        raise ConfigError("an offline run asks no model, so there is none to check")
    async with _connected(settings) as models:
        return await _check(settings, models, PromptBook.load())


def _recorder(folder: Path, held: dict[str, Recording] | None = None) -> Recorder:
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        raise ConfigError("the folder for recordings cannot be written") from None
    return Recorder(folder, held)


@asynccontextmanager
async def _connected(
    settings: Settings, only: Sequence[tuple[Provider, str]] = ()
) -> AsyncIterator[_Models]:
    """Every model that some role may use, once each, or only the ones named."""
    choices = only or list(
        dict.fromkeys(
            (choice.provider, choice.model)
            for role in ModelRole
            for choice in settings.models.roles.of(role).models
        )
    )
    async with cloud_http() as http:
        models: dict[tuple[Provider, str], _Model] = {}
        for provider, model in choices:
            if provider is Provider.AZURE:
                models[provider, model] = _on_azure(http, settings, model)
        on_bedrock = [model for provider, model in choices if provider is Provider.BEDROCK]
        if on_bedrock:
            # Finding AWS credentials may wait on a network.
            ready = await asyncio.to_thread(_on_bedrock, http, settings, on_bedrock)
            for model, provided in ready.items():
                name = model_name(settings, Provider.BEDROCK, model)
                models[Provider.BEDROCK, model] = _Model(name, provided)
        yield models


def _on_bedrock(
    http: httpx2.AsyncClient, settings: Settings, names: Sequence[str]
) -> dict[str, ModelProvider]:
    """Each vendor's models have an API of their own. Only those in use need to be signed in to."""
    unattended = settings.mode is Mode.DEPLOYED
    ready: dict[str, ModelProvider] = {}
    from_openai = [name for name in names if is_openai(name)]
    if from_openai:
        openai = bedrock_openai_client(http, settings.bedrock, unattended=unattended)
        ready |= {name: BedrockOpenAIProvider(openai, name) for name in from_openai}
    if len(from_openai) < len(names):
        claude = bedrock_client(http, settings.bedrock, unattended=unattended)
        ready |= {n: BedrockProvider(claude, n) for n in names if n not in from_openai}
    return ready


def model_name(settings: Settings, provider: Provider, model: str) -> str:
    """What logs, traces and recordings call it."""
    if provider is Provider.AZURE:
        model = settings.azure.deployment(model).model
    return f"{provider.value}.{model}"


def _on_azure(http: httpx2.AsyncClient, settings: Settings, size: str) -> _Model:
    azure = settings.azure
    endpoint, key = azure.endpoint_for(size), azure.key_for(size)
    if endpoint is None or key is None:
        raise ConfigError("no Azure endpoint or key")  # the settings already refuse this
    client = azure_client(http, str(endpoint), key)
    provider = AzureProvider(client, azure.deployment(size).deployment)
    return _Model(model_name(settings, Provider.AZURE, size), provider)


async def _check(settings: Settings, models: _Models, prompts: PromptBook) -> ModelCheck:
    """All at once, so the slowest model sets how long it takes."""
    request = _ready_request(prompts)
    seconds = settings.models.probe_seconds
    asked = [_problem_with(model.provider, request, seconds) for model in models.values()]
    problems = dict(zip(models, await asyncio.gather(*asked), strict=True))
    without = tuple(
        role
        for role in ModelRole
        if all(problems[c.provider, c.model] for c in settings.models.roles.of(role).models)
    )
    return ModelCheck({models[key].name: problem for key, problem in problems.items()}, without)


def _ready_request(prompts: PromptBook) -> ModelRequest:
    return ModelRequest(
        system=prompts.get(READY_PROMPT).text,
        user=json.dumps({}),
        schema_name=READY_PROMPT,
        schema=strict_schema(_Ready),
        effort="low",
        max_output_tokens=_READY_TOKENS,
    )


async def _problem_with(
    provider: ModelProvider, request: ModelRequest, seconds: float
) -> str | None:
    try:
        answer = await ask_within(provider, request, seconds)
        _Ready.model_validate_json(answer.text)
    except ProviderFailure as failure:
        return failure.reason
    except ValidationError:
        return ReplyUnusable.reason
    return None


async def _require(settings: Settings, model: _Model, prompts: PromptBook) -> None:
    request = _ready_request(prompts)
    problem = await _problem_with(model.provider, request, settings.models.probe_seconds)
    if problem is not None:
        raise ModelsNotReady(f"{model.name} cannot be recorded: {problem}")


def _require_a_model_for_each_role(check: ModelCheck) -> None:
    failed = {name: problem for name, problem in check.problems.items() if problem is not None}
    for name, problem in failed.items():
        _logger.warning("%s did not pass the startup check: %s", name, problem)
    if check.roles_without_a_model:
        roles = ", ".join(role.value for role in check.roles_without_a_model)
        reasons = "; ".join(f"{name}: {problem}" for name, problem in failed.items())
        raise ModelsNotReady(f"no working model for: {roles} ({reasons})")


def _candidate(
    rules: ModelsSettings,
    model: _Model,
    effort: Effort,
    timer: SystemTimer,
    listener: ResilienceListener,
) -> Candidate:
    return Candidate(
        name=model.name,
        provider=model.provider,
        effort=effort,
        breaker=Breaker(model.name, rules.breaker, timer, listener),
        cooldown=Cooldown(rules.cooldown, timer),
    )


def _fallback(
    settings: Settings,
    models: _Models,
    prompts: PromptBook,
    report: ModelReport,
    listener: ResilienceListener,
    recorder: Recorder | None,
) -> FallbackLLM:
    rules, timer = settings.models, SystemTimer()
    # One of each for a model, whichever roles use it: they share its limits and its outages.
    breakers = {k: Breaker(m.name, rules.breaker, timer, listener) for k, m in models.items()}
    cooldowns = {key: Cooldown(rules.cooldown, timer) for key in models}

    def plan(role: ModelRole) -> RolePlan:
        chosen = rules.roles.of(role)
        keys = [((c.provider, c.model), c.effort) for c in chosen.models]
        return RolePlan(
            candidates=tuple(
                Candidate(
                    name=models[key].name,
                    provider=models[key].provider,
                    effort=effort,
                    breaker=breakers[key],
                    cooldown=cooldowns[key],
                )
                for key, effort in keys
            ),
            deadline_seconds=chosen.deadline_seconds,
            reserve_seconds=chosen.fallback_reserve_seconds,
            shortest_try_seconds=rules.shortest_try_seconds,
            attempts=chosen.attempts,
            max_output_tokens=chosen.max_output_tokens,
            next_after_seconds=chosen.next_model_after_seconds,
        )

    return FallbackLLM(
        requests=RequestBook(prompts),
        plans={role: plan(role) for role in ModelRole},
        backoff=rules.backoff,
        timer=timer,
        chance=SystemChance(),
        report=report,
        listener=listener,
        recorder=recorder,
    )
