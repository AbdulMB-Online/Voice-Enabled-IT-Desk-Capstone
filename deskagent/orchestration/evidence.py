"""Reads the records a call's entry quotes. One that cannot be read is left out, never guessed."""

import asyncio
import logging
from collections.abc import Awaitable, Sequence
from typing import TypeVar

from deskagent.contracts import Agent, CallContext, CallId
from deskagent.domain.call.citations import Sources, articles_behind, incidents_behind
from deskagent.domain.call.report import NeedResult
from deskagent.guardrails.model_input import SecretNotIsolated, screen_model_input
from deskagent.ports import AgentPorts

RecordT = TypeVar("RecordT")

_logger = logging.getLogger(__name__)


async def read_sources(
    call_id: CallId, ports: AgentPorts, results: Sequence[NeedResult], seconds: float
) -> Sources:
    """Read together and given `seconds`, because the caller is waiting to hear how it ended."""
    context = CallContext(call_id=call_id, client=Agent.ORCHESTRATOR)
    refs, ids = incidents_behind(results), articles_behind(results)
    incidents = await asyncio.gather(
        *(_read(ports.incidents.incident(context, ref), call_id, seconds) for ref in refs)
    )
    articles = await asyncio.gather(
        *(_read(ports.knowledge.article(context, ref), call_id, seconds) for ref in ids)
    )
    return Sources(
        incidents={ref: found for ref, found in zip(refs, incidents, strict=True) if found},
        articles={ref: found for ref, found in zip(ids, articles, strict=True) if found},
    )


def safe_to_quote(text: str) -> bool:
    try:
        return screen_model_input(text) == text
    except SecretNotIsolated:
        return False


async def _read(record: Awaitable[RecordT], call_id: CallId, seconds: float) -> RecordT | None:
    try:
        return await asyncio.wait_for(record, seconds)
    except Exception as error:  # noqa: BLE001 - a missing quote must not cost the call its result
        _logger.warning(
            "could not read a source to quote: %s", type(error).__name__, extra={"call_id": call_id}
        )
        return None
