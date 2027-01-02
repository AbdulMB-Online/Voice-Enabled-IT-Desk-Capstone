"""Asks a role's models in order until one gives a reply that fits, within one deadline.

A role may start its next model while a slow one is still going. The first reply that fits is used.
What an answer says is never a reason to ask another model: a Critic's no is final.
Decisions: docs/adr/VOI-7-llm-adapter.md.
"""

import asyncio
import logging
from collections import deque
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from deskagent.adapters.llm.provider import (
    Misconfigured,
    ModelAnswer,
    ModelProvider,
    ProviderFailure,
    RateLimited,
    Refused,
    ReplyUnusable,
    SafetyBlocked,
    ask_within,
)
from deskagent.adapters.llm.recordings import Recorder
from deskagent.adapters.llm.requests import Prepared, RequestBook
from deskagent.contracts import CallContext, Contract, ModelRole, ResilienceEvent, SkippedModel
from deskagent.observability.model_report import ModelReport
from deskagent.ports import (
    Chance,
    CircuitOpen,
    ModelBlocked,
    ModelInputBlocked,
    ModelRefused,
    ModelUnavailable,
    PortError,
    ReplyDidNotFit,
    Timer,
    TransportFailure,
)
from deskagent.ports.llm import ReplyT
from deskagent.resilience.backoff import full_jitter
from deskagent.resilience.breaker import Breaker, Request
from deskagent.resilience.cooldown import Cooldown
from deskagent.resilience.events import ResilienceListener
from deskagent.settings import BackoffSettings, Effort

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Candidate:
    """One model a role may use. Roles that share a model share its breaker and its cooldown."""

    name: str
    provider: ModelProvider
    effort: Effort
    breaker: Breaker
    cooldown: Cooldown


@dataclass(frozen=True)
class RolePlan:
    candidates: tuple[Candidate, ...]
    deadline_seconds: float  # for the whole list
    reserve_seconds: float  # kept back for each model still to be tried
    shortest_try_seconds: float
    attempts: int
    max_output_tokens: int
    next_after_seconds: float | None = None  # None: the next one waits for a failure


@dataclass(frozen=True)
class _Waits:
    """How a wait before another try is chosen, reported and taken."""

    backoff: BackoffSettings
    timer: Timer
    chance: Chance
    listener: ResilienceListener


class _Resting(ProviderFailure):
    reason = "cooling_down"


class _NoTimeLeft(ProviderFailure):
    reason = "no_time_left"


class _CircuitOpen(ProviderFailure):
    reason = "circuit_open"


class _Overtaken(ProviderFailure):
    reason = "overtaken"  # it was still going when a later model answered


class FallbackLLM:
    def __init__(
        self,
        *,
        requests: RequestBook,
        plans: Mapping[ModelRole, RolePlan],
        backoff: BackoffSettings,
        timer: Timer,
        chance: Chance,
        report: ModelReport,
        listener: ResilienceListener,
        recorder: Recorder | None = None,
    ) -> None:
        self._requests = requests
        self._plans = plans
        self._waits = _Waits(backoff, timer, chance, listener)
        self._report = report
        self._recorder = recorder

    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        try:
            prepared = self._requests.prepare(role, prompt, data, reply)
        except ModelInputBlocked:
            await self._report.blocked(context)
            raise
        timer = self._waits.timer
        started = timer.elapsed()
        asking = _Asking(self._waits, context, prepared, self._plans[role])
        answered_by, answer = await asking.first_that_fits(reply)
        trace = prepared.trace(
            answered_by,
            tuple(asking.skipped),
            input_tokens=asking.input_tokens,
            output_tokens=asking.output_tokens,
        )
        await self._report.finished(
            context, trace, seconds=timer.elapsed() - started, text=prepared.text(answer)
        )
        if answered_by is None or answer is None:
            raise _why(asking.failures)
        if self._recorder is not None:
            self._recorder.keep(prepared, answered_by, answer)
        return answer


class _Asking:
    """One request on its way through a role's models."""

    def __init__(
        self, waits: _Waits, context: CallContext, prepared: Prepared, plan: RolePlan
    ) -> None:
        self._context = context
        self._prepared = prepared
        self._plan = plan
        self._waits = waits
        self._timer = waits.timer
        self._ends_at = self._timer.elapsed() + plan.deadline_seconds
        self.failures: list[ProviderFailure] = []
        self.skipped: list[SkippedModel] = []
        self.input_tokens = 0
        self.output_tokens = 0

    async def first_that_fits(self, reply: type[ReplyT]) -> tuple[str | None, ReplyT | None]:
        if self._plan.next_after_seconds is None:
            return await self._in_turn(reply)
        return await self._overlapping(reply, self._plan.next_after_seconds)

    async def _in_turn(self, reply: type[ReplyT]) -> tuple[str | None, ReplyT | None]:
        after = len(self._plan.candidates)
        for candidate in self._plan.candidates:
            after -= 1
            cutoff = self._ends_at - self._plan.reserve_seconds * after
            try:
                return candidate.name, await self._ask(candidate, cutoff, reply)
            except ProviderFailure as failure:
                self._failed(candidate, failure)
                if isinstance(failure, SafetyBlocked):
                    break
        return None, None

    async def _overlapping(
        self, reply: type[ReplyT], after: float
    ) -> tuple[str | None, ReplyT | None]:
        """Each model has until the deadline. The next one starts `after` seconds behind it, or
        at once when one fails. A model that is overtaken is stopped, which no breaker counts."""
        waiting = deque(self._plan.candidates)
        going: dict[asyncio.Task[ReplyT], Candidate] = {}
        try:
            while waiting or going:
                if waiting:
                    candidate = waiting.popleft()
                    asking = asyncio.create_task(self._ask(candidate, self._ends_at, reply))
                    going[asking] = candidate
                for task in await self._finished(going, after if waiting else None):
                    candidate = going.pop(task)
                    try:
                        answer = task.result()
                    except ProviderFailure as failure:
                        self._failed(candidate, failure)
                        if isinstance(failure, SafetyBlocked):
                            return None, None
                        continue
                    self._passed_over_for(candidate, going.values())
                    return candidate.name, answer
            return None, None
        finally:
            await _stop(going)

    async def _finished(
        self, going: Mapping[asyncio.Task[ReplyT], Candidate], seconds: float | None
    ) -> list[asyncio.Task[ReplyT]]:
        """Those that have ended, the earliest model first. None if the time ran out."""
        if seconds is None:
            await asyncio.wait(going, return_when=asyncio.FIRST_COMPLETED)
        else:
            alarm = asyncio.create_task(self._timer.sleep(seconds))
            try:
                await asyncio.wait({*going, alarm}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                await _stop([alarm])
        return [task for task in going if task.done()]

    def _passed_over_for(self, answered: Candidate, going: Iterable[Candidate]) -> None:
        """The trace names only the models before the one that answered, in their order."""
        reasons = {skip.model: skip.reason for skip in self.skipped}
        reasons |= {candidate.name: _Overtaken.reason for candidate in going}
        order = self._plan.candidates
        earlier = [each.name for each in order[: order.index(answered)]]
        self.skipped = [SkippedModel(model=name, reason=reasons[name]) for name in earlier]

    def _failed(self, candidate: Candidate, failure: ProviderFailure) -> None:
        self.failures.append(failure)
        self.skipped.append(SkippedModel(model=candidate.name, reason=failure.reason))
        if isinstance(failure, Misconfigured):
            # Only a person can fix this, so it must not pass as an ordinary fallback.
            _logger.error("%s: check its key, name and access", candidate.name)

    async def _ask(self, candidate: Candidate, cutoff: float, reply: type[ReplyT]) -> ReplyT:
        """Tries again only after a failure that may pass, and only if the wait fits."""
        if candidate.cooldown.seconds_left() > 0:
            raise _Resting
        attempt = 1
        while True:
            try:
                return await self._ask_once(candidate, cutoff, reply)
            except ProviderFailure as failure:
                may_pass = isinstance(failure, TransportFailure | RateLimited)
                if not may_pass or attempt == self._plan.attempts:
                    raise
                wait = candidate.cooldown.seconds_left() or full_jitter(
                    self._waits.backoff, attempt - 1, self._waits.chance
                )
                if not self._fits(wait, cutoff) or candidate.breaker.is_open:
                    raise
            await self._rest(candidate, wait, cutoff)
            attempt += 1
            await self._waits.listener.report(
                candidate.name, ResilienceEvent.RETRY, self._context, attempt=attempt
            )

    async def _rest(self, candidate: Candidate, wait: float, cutoff: float) -> None:
        """Another call may be told to wait longer meanwhile, so the model is looked at again."""
        while wait > 0:
            if not self._fits(wait, cutoff):
                raise _Resting
            await self._timer.sleep(wait)
            wait = candidate.cooldown.seconds_left()

    async def _ask_once(self, candidate: Candidate, cutoff: float, reply: type[ReplyT]) -> ReplyT:
        if not self._fits(0.0, cutoff):
            raise _NoTimeLeft
        request = self._prepared.request(
            effort=candidate.effort, max_output_tokens=self._plan.max_output_tokens
        )
        seconds = cutoff - self._timer.elapsed()

        async def work() -> ModelAnswer:
            return await ask_within(candidate.provider, request, seconds)

        try:
            answer = await candidate.breaker.send(self._context, Request.READ, work)
        except CircuitOpen:
            raise _CircuitOpen from None
        except RateLimited as limit:
            candidate.cooldown.limited(limit.retry_after)
            raise
        except ProviderFailure as failure:
            self._count(failure)
            if not isinstance(failure, TransportFailure):
                candidate.cooldown.answered()
            raise
        candidate.cooldown.answered()
        self._count(answer)
        try:
            return reply.model_validate_json(answer.text)
        except ValidationError:
            raise ReplyUnusable from None  # the original holds the model's own words

    def _fits(self, wait: float, cutoff: float) -> bool:
        return self._timer.elapsed() + wait + self._plan.shortest_try_seconds <= cutoff

    def _count(self, spent: ModelAnswer | ProviderFailure) -> None:
        self.input_tokens += spent.input_tokens
        self.output_tokens += spent.output_tokens


async def _stop(tasks: Collection[asyncio.Task[Any]]) -> None:
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


def _why(failures: list[ProviderFailure]) -> PortError:
    if any(isinstance(failure, SafetyBlocked) for failure in failures):
        return ModelBlocked()
    if all(isinstance(failure, Refused) for failure in failures):
        return ModelRefused()
    if all(isinstance(failure, ReplyUnusable) for failure in failures):
        return ReplyDidNotFit()
    return ModelUnavailable()
