"""What a contract test needs from a model adapter: the scripted one, and each real cloud."""

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from http.server import BaseHTTPRequestHandler
from typing import Any, Protocol

from deskagent.adapters.clock import FixedClock
from deskagent.adapters.fake import ScriptedLLM
from deskagent.adapters.llm.fallback import Candidate, FallbackLLM, RolePlan
from deskagent.adapters.llm.prompt_book import PromptBook
from deskagent.adapters.llm.provider import ModelProvider
from deskagent.adapters.llm.requests import RequestBook
from deskagent.adapters.memory import MemoryStores
from deskagent.contracts import Contract, ModelRole
from deskagent.observability.model_report import ModelReport
from deskagent.ports import LLMPort, ModelRefused, ModelUnavailable, PortError, ReplyDidNotFit
from deskagent.resilience.breaker import Breaker
from deskagent.resilience.cooldown import Cooldown
from deskagent.settings import BackoffSettings, BreakerRules, CooldownSettings
from support.broken_service import Behaviour, broken_service
from support.clouds import as_json, azure_at, azure_says, bedrock_at, bedrock_says
from support.models import NOW, PROMPT
from support.resilience import Heard
from support.timing import ManualTimer, ScriptedChance


class Judgement(Contract):
    """A reply shape made up for the tests."""

    approved: bool


class LLMHarness(Protocol):
    port: LLMPort

    def will_reply(self, role: ModelRole, prompt: str, reply: Contract) -> None: ...

    def will_fail(
        self, role: ModelRole, prompt: str, schema: type[Contract], error: PortError
    ) -> None: ...


class ScriptedHarness:
    def __init__(self) -> None:
        self.port = ScriptedLLM()

    def will_reply(self, role: ModelRole, prompt: str, reply: Contract) -> None:
        self.port.expect(role, prompt, reply)

    def will_fail(
        self, role: ModelRole, prompt: str, schema: type[Contract], error: PortError
    ) -> None:
        self.port.expect_failure(role, prompt, schema, error)


class CloudHarness:
    """Two models on one stand-in cloud, which gives both of them the same answer."""

    def __init__(self, says: Callable[[str], dict[str, Any]], refusal: dict[str, Any]) -> None:
        self.port: LLMPort = ScriptedLLM()
        self._says = says
        self._answers: dict[type[PortError], Behaviour] = {
            ModelUnavailable: as_json(503, {}),
            ModelRefused: as_json(200, refusal),
            ReplyDidNotFit: as_json(200, says("{}")),
        }
        self._answer: Behaviour = self._answers[ModelUnavailable]

    def behave(self, request: BaseHTTPRequestHandler) -> None:
        self._answer(request)

    def will_reply(self, role: ModelRole, prompt: str, reply: Contract) -> None:
        self._answer = as_json(200, self._says(reply.model_dump_json()))

    def will_fail(
        self, role: ModelRole, prompt: str, schema: type[Contract], error: PortError
    ) -> None:
        self._answer = self._answers[type(error)]


def with_fallback(
    provider: ModelProvider, prompts: PromptBook, role: ModelRole = ModelRole.CRITIC
) -> FallbackLLM:
    timer, heard = ManualTimer(), Heard()
    rules = BreakerRules(failures_in_a_row=3, window=10, failure_rate=0.5, open_seconds=30)
    rest = CooldownSettings(limits_in_a_row=3, rest_seconds=30)
    candidates = tuple(
        Candidate(name, provider, "low", Breaker(name, rules, timer, heard), Cooldown(rest, timer))
        for name in ("first", "second")
    )
    return FallbackLLM(
        requests=RequestBook(prompts),
        plans={role: RolePlan(candidates, 10, 4, 0.5, 2, 2000)},
        backoff=BackoffSettings(base_seconds=0.25, cap_seconds=2),
        timer=timer,
        chance=ScriptedChance(),
        report=ModelReport(MemoryStores().ports().traces, FixedClock(NOW)),
        listener=heard,
    )


@asynccontextmanager
async def scripted() -> AsyncIterator[LLMHarness]:
    yield ScriptedHarness()


@asynccontextmanager
async def azure() -> AsyncIterator[LLMHarness]:
    harness = CloudHarness(azure_says, azure_says(None, refusal="I cannot help with that"))
    with broken_service(harness.behave) as server:
        async with azure_at(server.url) as provider:
            harness.port = with_fallback(provider, PromptBook({PROMPT.name: PROMPT}))
            yield harness


@asynccontextmanager
async def bedrock() -> AsyncIterator[LLMHarness]:
    harness = CloudHarness(bedrock_says, bedrock_says(None, stop="refusal"))
    with broken_service(harness.behave) as server:
        async with bedrock_at(server.url) as provider:
            harness.port = with_fallback(provider, PromptBook({PROMPT.name: PROMPT}))
            yield harness


HARNESSES: dict[str, Callable[[], AbstractAsyncContextManager[LLMHarness]]] = {
    "scripted": scripted,
    "azure": azure,
    "bedrock": bedrock,
}
