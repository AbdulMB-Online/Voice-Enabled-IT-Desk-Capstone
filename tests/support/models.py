"""Models for tests: a provider that does what it is told, and everything around it."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from deskagent.adapters.clock import FixedClock
from deskagent.adapters.llm.fallback import Candidate, FallbackLLM, RolePlan
from deskagent.adapters.llm.prompt_book import Prompt, PromptBook
from deskagent.adapters.llm.provider import ModelAnswer, ModelRequest
from deskagent.adapters.llm.recordings import RecordedLLM, Recorder, load_recordings
from deskagent.adapters.llm.requests import RequestBook
from deskagent.adapters.memory import MemoryStores
from deskagent.contracts import (
    Agent,
    CallContext,
    CallId,
    Contract,
    GuardTrace,
    ModelRole,
    ModelTrace,
    RedactedText,
)
from deskagent.observability.model_report import ModelReport
from deskagent.ports import ModelTexts
from deskagent.resilience.breaker import Breaker
from deskagent.resilience.cooldown import Cooldown
from deskagent.settings import BackoffSettings, BreakerRules, CooldownSettings
from support.resilience import Heard
from support.timing import ManualTimer, ScriptedChance

RECORDINGS = Path(__file__).resolve().parents[2] / "evals" / "recordings"
CTX = CallContext(call_id=CallId("CALL-APP"), client=Agent.CRITIC)
PROMPT = Prompt(name="review", version="3", sha256="f" * 64, text="Review the write.")
NOW = datetime(2026, 7, 13, 9, 0)


class Question(Contract):
    about: RedactedText


class Verdict(Contract):
    approved: bool


YES, NO = '{"approved": true}', '{"approved": false}'


class ScriptedProvider:
    """Gives each outcome in turn. A number is how many seconds pass before the next outcome."""

    def __init__(self, timer: ManualTimer, *outcomes: str | Exception | float) -> None:
        self._timer = timer
        self._left = list(outcomes)
        self.asked: list[tuple[ModelRequest, float]] = []
        self.stopped = 0  # how often it was cut off before it had answered

    async def ask(self, request: ModelRequest, seconds: float) -> ModelAnswer:
        self.asked.append((request, seconds))
        outcome = self._left.pop(0)
        while isinstance(outcome, float):
            try:
                await self._timer.take(outcome)
            except asyncio.CancelledError:
                self.stopped += 1
                raise
            outcome = self._left.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return ModelAnswer(text=str(outcome), input_tokens=10, output_tokens=2)


def recorded_answers() -> RecordedLLM:
    """What real models once answered, from the shipped recordings."""
    report = ModelReport(MemoryStores().ports().traces, FixedClock(NOW))
    return RecordedLLM(RequestBook(PromptBook.load()), load_recordings(RECORDINGS), report)


@dataclass
class Bench:
    """Two models for the Critic, with six seconds between them and two kept for the second."""

    first: Sequence[str | Exception | float] = (YES,)
    second: Sequence[str | Exception | float] = (YES,)
    attempts: int = 2
    next_after: float | None = None  # None: the second is asked only once the first has failed
    recorder: Recorder | None = None
    timer: ManualTimer = field(default_factory=ManualTimer)
    heard: Heard = field(default_factory=Heard)
    texts: ModelTexts | None = None  # shown what each request was sent and answered

    def __post_init__(self) -> None:
        self.stores = MemoryStores()
        self.report = ModelReport(self.stores.ports().traces, FixedClock(NOW), self.texts)
        self.providers = [
            ScriptedProvider(self.timer, *self.first),
            ScriptedProvider(self.timer, *self.second),
        ]
        rest = CooldownSettings(limits_in_a_row=3, rest_seconds=30)
        self.cooldowns = [Cooldown(rest, self.timer) for _ in self.providers]
        candidates = tuple(
            self._candidate(*parts)
            for parts in zip(("first", "second"), self.providers, self.cooldowns, strict=True)
        )
        plan = RolePlan(
            candidates=candidates,
            deadline_seconds=6,
            reserve_seconds=2,
            shortest_try_seconds=0.5,
            attempts=self.attempts,
            next_after_seconds=self.next_after,
            max_output_tokens=2000,
        )
        self.llm = FallbackLLM(
            requests=RequestBook(PromptBook({"review": PROMPT})),
            plans={ModelRole.CRITIC: plan},
            backoff=BackoffSettings(base_seconds=0.25, cap_seconds=2),
            timer=self.timer,
            chance=ScriptedChance(),
            report=self.report,
            listener=self.heard,
            recorder=self.recorder,
        )

    def _candidate(self, name: str, provider: ScriptedProvider, cooldown: Cooldown) -> Candidate:
        rules = BreakerRules(failures_in_a_row=3, window=10, failure_rate=0.5, open_seconds=30)
        return Candidate(
            name=name,
            provider=provider,
            effort="medium",
            breaker=Breaker(name, rules, self.timer, self.heard),
            cooldown=cooldown,
        )

    async def ask(self, about: str = "a write") -> Verdict:
        return await self.llm.complete(
            CTX, ModelRole.CRITIC, "review", Question(about=RedactedText(about)), Verdict
        )

    def asked(self) -> list[int]:
        return [len(provider.asked) for provider in self.providers]

    async def traces(self) -> list[Any]:
        held = await self.stores.ports().trace_reads.events_for(CTX.call_id)
        return [e.detail for e in held if isinstance(e.detail, ModelTrace | GuardTrace)]

    async def skipped(self) -> list[tuple[str, str]]:
        (trace,) = await self.traces()
        return [(skip.model, skip.reason) for skip in trace.skipped]
